"""AI service for mutating database operations (requires approval)."""

from __future__ import annotations

import uuid as _uuid

from sqlalchemy import select, update

from app.ai.services.base import BaseAIService
from app.core.observability.logging import get_logger

logger = get_logger("app.ai.services.mutating")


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
        """Create a work item in the database."""
        if not self._has_db():
            return {"error": "No database session available"}
        db = self.db
        from app.models.work_item import WorkItem

        wi = WorkItem(
            id=_uuid.uuid4(),
            project_id=_uuid.UUID(project_id),
            title=title,
            description=description or None,
            type=item_type,
            priority=priority,
            status="needs_triage",
            reporter_id=self.current_user.id if self.current_user else None,
        )
        db.add(wi)
        await db.flush()
        return {"id": str(wi.id), "title": wi.title, "type": wi.type, "priority": wi.priority, "status": wi.status, "created": True}

    async def assign_work_item(self, work_item_id: str, assignee_id: str) -> dict:
        """Assign a work item to a user."""
        if not self._has_db():
            return {"error": "No database session available"}
        db = self.db
        from app.models.work_item import WorkItem

        result = await db.execute(
            update(WorkItem).where(WorkItem.id == _uuid.UUID(work_item_id)).values(owner_id=_uuid.UUID(assignee_id))
        )
        await db.flush()
        if result.rowcount == 0:
            return {"error": "Work item not found"}
        return {"work_item_id": work_item_id, "assignee_id": assignee_id, "assigned": True}

    async def update_work_item_status(self, work_item_id: str, new_status: str) -> dict:
        """Update a work item's status."""
        if not self._has_db():
            return {"error": "No database session available"}
        db = self.db
        from app.models.work_item import WorkItem, WorkItemStatus

        valid_statuses = {s.value for s in WorkItemStatus}
        if new_status not in valid_statuses:
            return {"error": f"Invalid status '{new_status}'. Valid: {sorted(valid_statuses)}"}

        result = await db.execute(
            update(WorkItem).where(WorkItem.id == _uuid.UUID(work_item_id)).values(status=new_status)
        )
        await db.flush()
        if result.rowcount == 0:
            return {"error": "Work item not found"}
        return {"work_item_id": work_item_id, "new_status": new_status, "updated": True}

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
        if not self._has_db():
            return {"error": "No database session available"}
        db = self.db
        from app.models.test_case import TestCase

        tc = TestCase(
            id=_uuid.uuid4(),
            project_id=_uuid.UUID(project_id),
            title=title,
            description=description or None,
            steps=steps or None,
            expected_result=expected_result or None,
            requirement_id=_uuid.UUID(requirement_id) if requirement_id else None,
        )
        db.add(tc)
        await db.flush()
        return {"id": str(tc.id), "title": tc.title, "created": True}

    async def detect_duplicates(self, text: str, project_id: str) -> dict:
        """Detect potential duplicate work items."""
        if not self._has_db():
            return {"error": "No database session available"}
        db = self.db
        from app.models.work_item import WorkItem

        result = await db.execute(select(WorkItem).where(WorkItem.project_id == _uuid.UUID(project_id)))
        existing_items = result.scalars().all()

        if not existing_items:
            return {"duplicates": [], "total_checked": 0}

        items_summary = "\n".join(
            f"- [{wi.id}] {wi.title} ({wi.type}, {wi.status})"
            for wi in existing_items[:100]
        )
        prompt = (
            f"你是一个重复检测专家。以下是项目中已有的工作项：\n{items_summary}\n\n"
            f"新的输入内容：\n{text}\n\n"
            '请判断新输入是否与已有工作项重复。输出 JSON：\n'
            '{"duplicates": [{"id": "uuid", "title": "标题", "similarity": 0.95, "reason": "原因"}]}\n'
            "只报告相似度 > 0.7 的项。"
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.1, max_tokens=512,
        )
        parsed = self._parse_json(response)
        return {"duplicates": parsed.get("duplicates", []), "total_checked": len(existing_items)}
