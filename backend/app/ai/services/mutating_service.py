"""AI service for mutating database operations (requires approval)."""

from __future__ import annotations

import uuid as _uuid

from fastapi import HTTPException

from app.ai.prompt_loader import prompts
from app.ai.providers.base import AIInvalidResponseError
from app.ai.services.base import BaseAIService
from app.core.observability.logging import get_logger

logger = get_logger("app.ai.services.mutating")


def _governed():
    """Import the governed work item use cases lazily.

    ``app.work_items.status`` (transitively) imports ``app.ai.service`` at
    module level, so importing the commands at module scope here would form
    a circular import once this module is loaded from that side.
    """
    from app.work_items.access import WorkItemPrincipal
    from app.work_items.commands import (
        create_work_item as create_work_item_command,
    )
    from app.work_items.commands import (
        update_work_item as update_work_item_command,
    )
    from app.models.work_item import WorkItemPriority, WorkItemType
    from app.work_items.schemas import WorkItemCreate, WorkItemUpdate
    from app.work_items.status import (
        WorkItemStatusConflict,
        WorkItemStatusRejected,
    )

    return (
        WorkItemPrincipal,
        create_work_item_command,
        update_work_item_command,
        WorkItemCreate,
        WorkItemUpdate,
        WorkItemStatusConflict,
        WorkItemType,
        WorkItemPriority,
        WorkItemStatusRejected,
    )


def _rejection(exc: Exception) -> dict:
    """Map a governed-use-case rejection to the tool error protocol."""
    from app.work_items.status import WorkItemStatusConflict, WorkItemStatusRejected

    if isinstance(exc, WorkItemStatusConflict):
        return {
            "error": "事项已被其他人更新，请刷新后重试",
            "code": "revision_conflict",
        }
    if isinstance(exc, WorkItemStatusRejected):
        return {"error": str(exc), "code": "invalid_transition"}
    if isinstance(exc, HTTPException):
        return {"error": str(exc.detail), "code": f"http_{exc.status_code}"}
    return {"error": str(exc)}


class MutatingAIService(BaseAIService):
    """Handles AI-driven database mutations (create/update work items, etc.)."""

    async def create_work_item(
        self,
        title: str,
        project_id: str,
        description: str = "",
        item_type: str = "task",
        priority: str = "medium",
    ) -> dict:
        """Create a work item through the governed use case.

        Approval of the agent tool call is not a permission exemption: the
        same project-membership, owner, and association rules as Web/MCP
        apply to the AI service's identity.
        """
        db = self.db
        if db is None:
            return {"error": "No database session available"}
        if self.current_user is None:
            return {"error": "No authenticated user for this agent run"}

        (
            WorkItemPrincipal,
            create_work_item_command,
            _update_command,
            WorkItemCreate,
            _WorkItemUpdate,
            _conflict,
            item_type_cls,
            priority_cls,
            _rejected,
        ) = _governed()
        payload = WorkItemCreate(
            title=title,
            description=description or None,
            type=item_type_cls(item_type),
            priority=priority_cls(priority),
            project_id=_uuid.UUID(project_id),
        )
        try:
            wi = await create_work_item_command(
                db,
                WorkItemPrincipal.from_request(self.current_user),
                payload,
                entrypoint="agent",
            )
        except (HTTPException, _conflict, _rejected) as exc:
            return _rejection(exc)
        return {"id": str(wi.id), "title": wi.title, "type": wi.type, "priority": wi.priority, "status": wi.status, "created": True}

    async def assign_work_item(
        self,
        work_item_id: str,
        assignee_id: str,
        expected_revision: int | None = None,
    ) -> dict:
        """Assign a work item through the governed update use case."""
        db = self.db
        if db is None:
            return {"error": "No database session available"}
        if self.current_user is None:
            return {"error": "No authenticated user for this agent run"}

        (
            WorkItemPrincipal,
            _create_command,
            update_work_item_command,
            _WorkItemCreate,
            WorkItemUpdate,
            _conflict,
            _item_type_cls,
            _priority_cls,
            _rejected,
        ) = _governed()
        payload = WorkItemUpdate(
            owner_id=_uuid.UUID(assignee_id),
            expected_revision=expected_revision,
        )
        try:
            wi = await update_work_item_command(
                db,
                WorkItemPrincipal.from_request(self.current_user),
                _uuid.UUID(work_item_id),
                payload,
                entrypoint="agent",
            )
        except (HTTPException, _conflict, _rejected) as exc:
            return _rejection(exc)
        return {"work_item_id": work_item_id, "assignee_id": assignee_id, "assigned": True, "revision": wi.revision}

    async def update_work_item_status(
        self,
        work_item_id: str,
        new_status: str,
        expected_revision: int | None = None,
    ) -> dict:
        """Update a work item's status through the governed update use case.

        Workflow validation and optimistic concurrency match the Web/MCP
        behavior; a stale expected revision is reported, never clobbered.
        """
        db = self.db
        if db is None:
            return {"error": "No database session available"}
        if self.current_user is None:
            return {"error": "No authenticated user for this agent run"}

        from app.models.work_item import WorkItemStatus

        valid_statuses = {s.value for s in WorkItemStatus}
        if new_status not in valid_statuses:
            return {"error": f"Invalid status '{new_status}'. Valid: {sorted(valid_statuses)}"}

        (
            WorkItemPrincipal,
            _create_command,
            update_work_item_command,
            _WorkItemCreate,
            WorkItemUpdate,
            _conflict,
            _item_type_cls,
            _priority_cls,
            _rejected,
        ) = _governed()
        payload = WorkItemUpdate(
            status=WorkItemStatus(new_status),
            expected_revision=expected_revision,
        )
        try:
            wi = await update_work_item_command(
                db,
                WorkItemPrincipal.from_request(self.current_user),
                _uuid.UUID(work_item_id),
                payload,
                entrypoint="agent",
            )
        except (HTTPException, _conflict, _rejected) as exc:
            return _rejection(exc)
        return {"work_item_id": work_item_id, "new_status": new_status, "updated": True, "revision": wi.revision}

    async def create_test_case(
        self,
        project_id: str,
        title: str,
        requirement_id: str | None = None,
        description: str = "",
        steps: str = "",
        expected_result: str = "",
    ) -> dict:
        """Create a test case in the database."""
        db = self.db
        if db is None:
            return {"error": "No database session available"}
        from app.models.test_case import TestCase

        # JR-M08: requirements merged into work items — a requirement_id
        # argument resolves to its requirement-kind work item.
        linked_work_item_id = None
        if requirement_id:
            from app.ai.entity_text import resolve_requirement_work_item_id

            linked_work_item_id = await resolve_requirement_work_item_id(
                db, requirement_id
            )
            if linked_work_item_id is None:
                return {"error": "需求不存在", "requirement_id": requirement_id}

        tc = TestCase(
            id=_uuid.uuid4(),
            project_id=_uuid.UUID(project_id),
            title=title,
            description=description or None,
            steps=steps or None,
            expected_result=expected_result or None,
            work_item_id=linked_work_item_id,
        )
        db.add(tc)
        await db.flush()
        return {"id": str(tc.id), "title": tc.title, "created": True}

    async def detect_duplicates(
        self, text: str, project_id: str,
        *, current_work_item_id: str | None = None,
    ) -> dict:
        """Detect potential duplicate work items.

        R4-D02: ``current_work_item_id`` is always excluded, so an item being
        edited never shows up as its own duplicate candidate.
        """
        db = self.db
        if db is None:
            return {"error": "No database session available"}
        from sqlalchemy import select

        from app.models.work_item import WorkItem

        result = await db.execute(select(WorkItem).where(WorkItem.project_id == _uuid.UUID(project_id)))
        existing_items = [
            item for item in result.scalars().all()
            if current_work_item_id is None or str(item.id) != str(current_work_item_id)
        ]

        if not existing_items:
            return {"duplicates": [], "total_checked": 0}

        items_summary = "\n".join(
            f"- [{wi.id}] {wi.title} ({wi.type}, {wi.status})"
            for wi in existing_items[:100]
        )
        prompt = prompts.get("mutating", "detect_duplicates", items=items_summary, text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.1, max_tokens=2048,
            **self._structured_response_options(),
        )
        try:
            parsed = self._parse_json(response)
        except AIInvalidResponseError as exc:
            # R6-F01: an unparseable answer fails explicitly (same contract as
            # a structurally invalid one), never as a wrapped/successful result.
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_duplicate_response"}) from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("duplicates"), list):
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_duplicate_response"})
        by_id = {str(item.id): item for item in existing_items}
        duplicates = []
        for candidate in parsed.get("duplicates", []):
            if not isinstance(candidate, dict):
                continue
            item = by_id.get(str(candidate.get("id", "")))
            if item is None:
                continue
            similarity = candidate.get("similarity")
            if not isinstance(similarity, int | float) or isinstance(similarity, bool):
                similarity = None
            else:
                similarity = max(0.0, min(float(similarity), 1.0))
            duplicates.append({
                "id": str(item.id),
                "key": item.key,
                "title": item.title,
                "status": item.status,
                "similarity": similarity,
                "reason": str(candidate.get("reason", ""))[:500],
            })
        return {"duplicates": duplicates, "total_checked": len(existing_items)}
