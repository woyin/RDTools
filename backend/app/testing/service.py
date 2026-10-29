"""Test case service layer, including the AI Draft lifecycle.

An AI Draft (TestCaseDraft) is a candidate set of test cases awaiting human
review; adopting it is the only path by which generated content becomes
formal TestCase records. All draft entry points enforce the caller's
identity here — project permission and API-key scope intersect — so a
source the caller cannot view can never reach the model prompt.
"""

from __future__ import annotations

import hashlib
import json
import uuid

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.decisions import record_decision
from app.ai.providers.base import AIInvalidResponseError
from app.ai.service import AIService
from app.core.base_crud import crud_service, not_found_error
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.test_case import TestCase
from app.models.ai_decision import AIDecisionType
from app.models.draft_adoption import DraftAdoption
from app.models.test_case_draft import TestCaseDraft
from app.models.user import UserRole
from app.ai.entity_text import resolve_requirement_work_item_id
from app.models.work_item import WorkItem
from app.testing.schemas import (
    DraftAdoptResponse,
    DraftEditItem,
    DraftEditRequest,
    TestCaseCreate,
    TestCaseUpdate,
)
from app.work_items.access import WorkItemPrincipal



def _draft_item_ids(draft: TestCaseDraft) -> set[str]:
    """Ids of the entries a draft currently carries."""
    existing_ids: set[str] = set()
    if isinstance(draft.payload, dict):
        for item in draft.payload.get("test_cases") or []:
            if isinstance(item, dict) and item.get("item_id"):
                existing_ids.add(str(item["item_id"]))
    return existing_ids


def _draft_coverage_item_ids(draft: TestCaseDraft) -> set[str]:
    """Ids of the acceptance items the draft was generated from."""
    return {
        str(entry.get("id"))
        for entry in (draft.payload.get("acceptance_items") or [])
        if isinstance(entry, dict) and entry.get("id")
    }


def _normalize_draft_entries(
    items: list[DraftEditItem],
    *,
    existing_ids: set[str],
    coverage_items: set[str],
) -> list[dict]:
    """Validate edited entries, keeping stable ids and allocating new ones."""
    normalized: list[dict] = []
    for index, entry in enumerate(items):
        if not entry.title.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"第 {index + 1} 条缺少有效标题",
            )
        item_id = _claim_draft_entry_id(entry, index, existing_ids)
        invalid_coverage = set(entry.covered_acceptance_item_ids) - coverage_items
        if invalid_coverage:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"第 {index + 1} 条引用了不属于该草稿的验收项",
            )
        normalized_item: dict = {
            "item_id": item_id,
            "title": entry.title.strip(),
            "steps": entry.steps,
            "expected_result": entry.expected_result,
        }
        if coverage_items:
            normalized_item["covered_acceptance_item_ids"] = list(dict.fromkeys(
                entry.covered_acceptance_item_ids
            ))
        normalized.append(normalized_item)
    return normalized


def _claim_draft_entry_id(
    entry: DraftEditItem, index: int, existing_ids: set[str]
) -> str:
    """Return the id to store for an edited entry, consuming it if reused."""
    item_id = entry.item_id
    if item_id is None:
        return uuid.uuid4().hex
    if item_id not in existing_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"第 {index + 1} 条引用了不属于该草稿的条目 ID",
        )
    existing_ids.discard(item_id)  # no duplicate ids in one draft
    return item_id


def _generation_mode(ai_service: AIService) -> str | None:
    """Provider class name when a real provider is wired; None otherwise."""
    provider = getattr(ai_service, "provider", None)
    return type(provider).__name__ if provider is not None else None


class TestCaseService:

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._crud = crud_service(TestCase, db)

    # ------------------------------------------------------------------
    # Shared access helpers
    # ------------------------------------------------------------------

    async def _ensure_draft_visible(
        self, principal: WorkItemPrincipal, draft: TestCaseDraft
    ) -> None:
        """View access for one draft: scope + project testing.view."""
        if principal.scopes.restricts_projects() and str(draft.project_id) not in (
            principal.scopes.projects
        ):
            raise not_found_error("用例草稿")
        await ensure_project_permission(
            self.db,
            principal.user,
            draft.project_id,
            PermissionResource.testing,
            PermissionAction.view,
        )

    def _visible_projects_condition(self, principal: WorkItemPrincipal):
        """WHERE fragment limiting drafts to the caller's visible projects."""
        user = principal.user
        conditions = []
        if user.role != UserRole.admin.value:
            member_of = select(ProjectMember.project_id).where(
                ProjectMember.user_id == user.id
            )
            owned = select(Project.id).where(Project.owner_id == user.id)
            conditions.append(
                or_(
                    TestCaseDraft.project_id.in_(member_of),
                    TestCaseDraft.project_id.in_(owned),
                )
            )
        if principal.scopes.restricts_projects():
            conditions.append(
                TestCaseDraft.project_id.in_(principal.scopes.projects)
            )
        if not conditions:
            return None
        if len(conditions) == 1:
            return conditions[0]
        from sqlalchemy import and_

        return and_(*conditions)

    async def get_test_case(self, test_case_id: uuid.UUID) -> TestCase:
        return await self._crud.get(test_case_id)

    async def list_test_cases(
        self,
        project_id: uuid.UUID | None = None,
        work_item_id: uuid.UUID | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> list[TestCase]:
        query = select(TestCase)
        if project_id:
            query = query.where(TestCase.project_id == project_id)
        if work_item_id:
            query = query.where(TestCase.work_item_id == work_item_id)
        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_by_requirement(self, requirement_id: uuid.UUID) -> list[TestCase]:
        # JR-M08: the id may be a work item id or a pre-merge requirement id.
        resolved_id = await resolve_requirement_work_item_id(self.db, str(requirement_id))
        if resolved_id is None:
            raise not_found_error("需求")
        result = await self.db.execute(
            select(TestCase).where(TestCase.work_item_id == resolved_id)
        )
        return list(result.scalars().all())

    async def list_by_work_item(self, work_item_id: uuid.UUID) -> list[TestCase]:
        result = await self.db.execute(
            select(TestCase).where(TestCase.work_item_id == work_item_id)
        )
        return list(result.scalars().all())

    async def create_test_case(self, data: TestCaseCreate) -> TestCase:
        return await self._crud.create(data)

    async def update_test_case(
        self, test_case_id: uuid.UUID, data: TestCaseUpdate
    ) -> TestCase:
        test_case = await self._crud.get(test_case_id)
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(test_case, field, getattr(value, "value", value))
        await self.db.flush()
        await self.db.refresh(test_case)
        return test_case

    async def delete_test_case(self, test_case_id: uuid.UUID) -> None:
        await self._crud.delete(test_case_id)

    # ------------------------------------------------------------------
    # AI Draft lifecycle
    # ------------------------------------------------------------------

    async def _load_generation_records(
        self,
        requirement_id: uuid.UUID | None,
        work_item_id: uuid.UUID | None,
    ) -> tuple[WorkItem | None, WorkItem | None]:
        """Load the work item and requirement a draft generation refers to."""
        work_item = None
        requirement_item = None
        if work_item_id:
            work_item = await self.db.get(WorkItem, work_item_id)
            if not work_item:
                raise not_found_error("事项")
            if work_item.project_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="事项未关联项目",
                )
        if requirement_id:
            # JR-M08: resolve a requirement reference (work item id or a
            # pre-merge requirement id via legacy_id_map) to its work item.
            resolved_id = await resolve_requirement_work_item_id(
                self.db, str(requirement_id)
            )
            if resolved_id is None:
                raise not_found_error("需求")
            requirement_item = await self.db.get(WorkItem, resolved_id)
            if requirement_item is None:
                raise not_found_error("需求")
        return work_item, requirement_item

    @staticmethod
    def _generation_source_project(
        work_item: WorkItem | None, requirement_item: WorkItem | None
    ) -> uuid.UUID:
        """Return the source project, rejecting absent or cross-project sources."""
        if (
            work_item is not None
            and requirement_item is not None
            and requirement_item.project_id != work_item.project_id
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="需求与事项不属于同一项目",
            )
        source_project = (
            work_item.project_id if work_item is not None else None
        ) or (requirement_item.project_id if requirement_item is not None else None)
        if source_project is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="必须提供 requirement_id 或 work_item_id",
            )
        return source_project

    async def _load_generation_source(
        self,
        principal: WorkItemPrincipal,
        requirement_id: uuid.UUID | None,
        work_item_id: uuid.UUID | None,
    ) -> tuple[str, str, uuid.UUID, int | None, WorkItem]:
        """Resolve the source record and return its prompt material and revision.

        Enforces view permission on the resolved project BEFORE any model
        call, and rejects cross-project requirement/work_item combinations.
        """
        work_item, requirement_item = await self._load_generation_records(
            requirement_id, work_item_id
        )
        source_project = self._generation_source_project(work_item, requirement_item)

        # The caller must be able to view the source project before its
        # content enters a model prompt.
        if principal.scopes.restricts_projects() and str(source_project) not in (
            principal.scopes.projects
        ):
            raise not_found_error("来源")
        await ensure_project_permission(
            self.db,
            principal.user,
            source_project,
            PermissionResource.testing,
            PermissionAction.view,
        )

        source = work_item if work_item is not None else requirement_item
        assert source is not None
        return (
            source.title,
            source.description or source.acceptance_criteria or "",
            source_project,
            source.revision,
            source,
        )

    async def generate_draft(
        self,
        principal: WorkItemPrincipal,
        requirement_id: uuid.UUID | None,
        work_item_id: uuid.UUID | None,
        test_type: str,
        ai_service: AIService,
        acceptance_item_ids: list[str] | None = None,
    ) -> TestCaseDraft:
        source_title, source_description, source_project, source_revision, source_item = (
            await self._load_generation_source(
                principal, requirement_id, work_item_id
            )
        )
        raw_acceptance_items = source_item.acceptance_items or []
        available_acceptance_items = {
            str(entry.get("id")): {
                "id": str(entry.get("id")),
                "text": str(entry.get("text", "")),
            }
            for entry in raw_acceptance_items
            if isinstance(entry, dict) and entry.get("id") and entry.get("text")
        }
        selected_ids = (
            list(available_acceptance_items)
            if acceptance_item_ids is None
            else acceptance_item_ids
        )
        if len(selected_ids) != len(set(selected_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="验收项 ID 存在重复",
            )
        if any(item_id not in available_acceptance_items for item_id in selected_ids):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="选中的验收项不属于来源事项",
            )
        selected_acceptance_items = [
            available_acceptance_items[item_id] for item_id in selected_ids
        ]
        source_text = f"事项：{source_title}\n描述：{source_description}"
        if selected_acceptance_items:
            source_text += "\n验收项（只可使用这些 ID 建立覆盖关系）：\n" + "\n".join(
                f"- ID: {entry['id']}；内容: {entry['text']}"
                for entry in selected_acceptance_items
            )

        from app.ai.features import ensure_ai_feature_enabled
        from app.ai.providers.base import AIUsageContext, bind_usage_context

        await ensure_ai_feature_enabled(self.db, source_project, "test.draft")
        resolved_work_item_id = source_item.id
        provider = getattr(ai_service, "provider", None)
        model = getattr(provider, "model", None)
        context = AIUsageContext(
            project_id=source_project,
            user_id=principal.user.id,
            task_type="test_case_generation",
            feature_id="test.draft",
            model_name=model,
            subject_id=str(resolved_work_item_id),
            work_item_id=resolved_work_item_id,
            prompt_version="testing.generate_test_cases",
        )
        if provider is None:
            # Keep service-level test doubles and legacy facades usable; the
            # production AIService always has a provider and receives full
            # usage/budget attribution below.
            payload = await ai_service.generate_test_cases(
                text=source_text,
                test_type=test_type,
            )
        else:
            contextual_service = AIService(
                provider=bind_usage_context(provider, context),
                usage_context=context,
            )
            payload = await contextual_service.generate_test_cases(
                text=source_text,
                test_type=test_type,
            )
        if not isinstance(payload, dict):
            # R6-F01: a non-object answer is an explicit failure, never wrapped
            # as {"raw_response": ...} and persisted as a reviewable draft.
            raise AIInvalidResponseError(
                "ai_invalid_test_case_response",
                "上游 AI 未返回结构化用例草稿，未保存草稿；原始输入已保留，请重试。",
            )
        payload = self._with_stable_item_ids(payload)
        cases = payload.get("test_cases")
        if isinstance(cases, list) and selected_acceptance_items:
            allowed_coverage = set(selected_ids)
            for case in cases:
                if not isinstance(case, dict):
                    continue
                suggested_coverage = case.get("covered_acceptance_item_ids", [])
                case["covered_acceptance_item_ids"] = list(dict.fromkeys(
                    str(item_id)
                    for item_id in suggested_coverage
                    if str(item_id) in allowed_coverage
                )) if isinstance(suggested_coverage, list) else []
            payload["acceptance_items"] = selected_acceptance_items
        draft = TestCaseDraft(
            project_id=source_project,
            work_item_id=resolved_work_item_id,
            suggested_by=principal.user.id,
            test_type=test_type,
            payload=payload,
            revision=1,
            original_payload=payload,
            source_revision=source_revision,
            source_hash=hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
            generation_mode=_generation_mode(ai_service),
            generation_model=getattr(getattr(ai_service, "provider", None), "model", None),
            prompt_version="testing.generate_test_cases",
        )
        self.db.add(draft)
        await self.db.flush()
        await self.db.refresh(draft)
        return draft

    @staticmethod
    def _with_stable_item_ids(payload: dict) -> dict:
        """Give every draft entry a stable item_id (idempotent on replays)."""
        cases = payload.get("test_cases") if isinstance(payload, dict) else None
        if not isinstance(cases, list):
            return payload
        for item in cases:
            if isinstance(item, dict) and not item.get("item_id"):
                item["item_id"] = uuid.uuid4().hex
        return payload

    async def list_drafts(
        self,
        principal: WorkItemPrincipal,
        project_id: uuid.UUID | None = None,
        pending_only: bool = True,
        skip: int = 0,
        limit: int = 50,
    ) -> list[TestCaseDraft]:
        """List drafts the caller may see; visibility filters precede paging."""
        query = select(TestCaseDraft)
        visibility = self._visible_projects_condition(principal)
        if visibility is not None:
            query = query.where(visibility)
        if project_id:
            query = query.where(TestCaseDraft.project_id == project_id)
        if pending_only:
            query = query.where(TestCaseDraft.accepted.is_(None))
        query = query.order_by(TestCaseDraft.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_draft(
        self, principal: WorkItemPrincipal, draft_id: uuid.UUID
    ) -> TestCaseDraft:
        draft = await self.db.get(TestCaseDraft, draft_id)
        if not draft:
            raise not_found_error("用例草稿")
        await self._ensure_draft_visible(principal, draft)
        return draft

    def _adopt_test_case(self, draft: TestCaseDraft, item: dict) -> TestCase | None:
        """Build one TestCase from a draft item; None for malformed entries."""
        if not isinstance(item, dict) or not item.get("title"):
            return None
        allowed_coverage = {
            str(entry.get("id"))
            for entry in (draft.payload.get("acceptance_items") or [])
            if isinstance(entry, dict) and entry.get("id")
        }
        raw_coverage = item.get("covered_acceptance_item_ids", [])
        if not isinstance(raw_coverage, list):
            raw_coverage = []
        test_case = TestCase(
            project_id=draft.project_id,
            work_item_id=draft.work_item_id,
            title=str(item["title"])[:500],
            steps=item.get("steps"),
            expected_result=item.get("expected") or item.get("expected_result"),
            type=draft.test_type,
            status="ready",
            ai_generated=True,
            covered_acceptance_item_ids=[
                str(acceptance_id)
                for acceptance_id in raw_coverage
                if str(acceptance_id) in allowed_coverage
            ],
        )
        self.db.add(test_case)
        return test_case

    async def _replay_receipt(
        self,
        draft_id: uuid.UUID,
        operation_id: str,
        request_hash: str,
    ) -> DraftAdoptResponse | None:
        """Return the original response for a repeated identical operation.

        A different request reusing the same operation id is rejected: the
        idempotency key must never silently alias two different decisions.
        """
        result = await self.db.execute(
            select(DraftAdoption).where(
                DraftAdoption.draft_id == draft_id,
                DraftAdoption.operation_id == operation_id,
            )
        )
        receipt = result.scalar_one_or_none()
        if receipt is None:
            return None
        if receipt.request_hash != request_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="操作 ID 已被其他请求使用，且请求内容不一致",
            )
        return DraftAdoptResponse(
            draft_id=draft_id,
            adopted_case_ids=[
                uuid.UUID(value) for value in (receipt.created_case_ids or [])
            ],
            receipt_id=receipt.id,
            replayed=True,
        )

    async def _claim_undecided_draft(
        self,
        draft_id: uuid.UUID,
        *,
        accept: bool,
        feedback: str | None,
        expected_revision: int | None,
    ) -> TestCaseDraft:
        """CAS an undecided draft to decided; one competing writer wins."""
        from sqlalchemy import update

        conditions = [
            TestCaseDraft.id == draft_id,
            TestCaseDraft.accepted.is_(None),
        ]
        values: dict = {"accepted": accept}
        if accept is False:
            values["feedback"] = feedback
        if expected_revision is not None:
            conditions.append(TestCaseDraft.revision == expected_revision)
            values["revision"] = TestCaseDraft.revision + 1
        else:
            values["revision"] = TestCaseDraft.revision + 1
        result = await self.db.execute(
            update(TestCaseDraft)
            .where(*conditions)
            .values(**values)
            .returning(TestCaseDraft.id)
        )
        if result.scalar_one_or_none() is not None:
            claimed = await self.db.get(TestCaseDraft, draft_id)
            assert claimed is not None
            return claimed
        # Lost the race (or stale revision): report the current reality.
        draft = await self.db.get(TestCaseDraft, draft_id)
        if draft is None:
            raise not_found_error("用例草稿")
        if draft.accepted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="草稿已被处理，不能重复采纳或拒绝",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="草稿已被其他人更新，请刷新后重试",
        )

    async def edit_draft(
        self,
        principal: WorkItemPrincipal,
        draft_id: uuid.UUID,
        data: DraftEditRequest,
    ) -> TestCaseDraft:
        """Replace a pending draft's entries at an explicit revision.

        Existing entries keep their stable item_id; new entries get fresh
        ids. ``original_payload`` is never touched — it always reflects the
        first generation. Decided drafts are immutable; regenerate instead.
        """
        draft = await self.get_draft(principal, draft_id)
        await ensure_project_permission(
            self.db,
            principal.user,
            draft.project_id,
            PermissionResource.testing,
            PermissionAction.edit,
        )
        if draft.accepted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="草稿已被处理，不能修改；请重新生成",
            )

        coverage_items = _draft_coverage_item_ids(draft)
        normalized = _normalize_draft_entries(
            data.items,
            existing_ids=_draft_item_ids(draft),
            coverage_items=coverage_items,
        )

        from sqlalchemy import update as _update

        result = await self.db.execute(
            _update(TestCaseDraft)
            .where(
                TestCaseDraft.id == draft_id,
                TestCaseDraft.revision == data.expected_revision,
                TestCaseDraft.accepted.is_(None),
            )
            .values(
                payload={
                    "test_cases": normalized,
                    **({"acceptance_items": draft.payload["acceptance_items"]} if coverage_items else {}),
                },
                revision=TestCaseDraft.revision + 1,
            )
            .returning(TestCaseDraft.id)
        )
        if result.scalar_one_or_none() is None:
            await self._raise_draft_edit_conflict(draft_id)
        await self.db.refresh(draft)
        return draft

    async def _raise_draft_edit_conflict(self, draft_id: uuid.UUID) -> None:
        """Explain why a draft edit lost its compare-and-swap."""
        current = await self.db.get(TestCaseDraft, draft_id)
        if current is None:
            raise not_found_error("用例草稿")
        if current.accepted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="草稿已被处理，不能修改；请重新生成",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="草稿已被其他人更新，请刷新后重试",
        )

    def _resolve_selected_items(
        self, draft: TestCaseDraft, item_ids: list[str] | None
    ) -> list[dict]:
        """Resolve the adopt selection against the draft's current entries.

        An explicit selection must be non-empty, duplicate-free, and fully
        contained in this draft — never entries from another draft.
        """
        raw_cases = (
            draft.payload.get("test_cases")
            if isinstance(draft.payload, dict)
            else None
        )
        if not isinstance(raw_cases, list) or not raw_cases:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="草稿载荷中没有可用的用例，请重新生成",
            )
        if item_ids is None:
            return [item for item in raw_cases if isinstance(item, dict)]
        if len(item_ids) != len(set(item_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="采纳的条目 ID 存在重复",
            )
        by_id = {
            str(item.get("item_id")): item
            for item in raw_cases
            if isinstance(item, dict) and item.get("item_id")
        }
        missing = [item_id for item_id in item_ids if item_id not in by_id]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="选中条目不属于该草稿",
            )
        return [by_id[item_id] for item_id in item_ids]

    async def _ensure_source_reconfirmed(
        self,
        draft: TestCaseDraft,
        expected_revision: int | None,
    ) -> None:
        """A changed source requires the reviewer to confirm what they saw.

        When the source record's revision has moved on since generation, the
        caller must send the draft revision they actually reviewed
        (``expected_revision``) — silently adopting against a changed source
        is rejected.
        """
        if expected_revision is not None or draft.source_revision is None:
            return
        source_revision_now: int | None = None
        if draft.work_item_id is not None:
            work_item = await self.db.get(WorkItem, draft.work_item_id)
            if work_item is not None:
                source_revision_now = work_item.revision
        elif draft.work_item_id is not None:
            resolved_id = await resolve_requirement_work_item_id(
                self.db, str(draft.work_item_id)
            )
            if resolved_id is not None:
                requirement_item = await self.db.get(WorkItem, resolved_id)
                if requirement_item is not None:
                    source_revision_now = requirement_item.revision
        if (
            source_revision_now is not None
            and source_revision_now != draft.source_revision
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="来源已发生变化，请复核当前草稿版本后携带版本号重试",
            )

    async def adopt_draft(
        self,
        principal: WorkItemPrincipal,
        draft_id: uuid.UUID,
        *,
        operation_id: str | None = None,
        expected_revision: int | None = None,
        request_hash: str | None = None,
        item_ids: list[str] | None = None,
    ) -> DraftAdoptResponse:
        draft = await self.get_draft(principal, draft_id)
        await ensure_project_permission(
            self.db,
            principal.user,
            draft.project_id,
            PermissionResource.testing,
            PermissionAction.create,
        )
        if operation_id and request_hash:
            replay = await self._replay_receipt(draft_id, operation_id, request_hash)
            if replay is not None:
                return replay
        if draft.accepted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="草稿已被处理，不能重复采纳或拒绝",
            )
        selected_items = self._resolve_selected_items(draft, item_ids)
        await self._ensure_source_reconfirmed(draft, expected_revision)
        was_edited = draft.revision > 1
        selection_reduced = item_ids is not None and len(item_ids) < len(
            draft.payload.get("test_cases") or []
        )
        draft = await self._claim_undecided_draft(
            draft_id,
            accept=True,
            feedback=None,
            expected_revision=expected_revision,
        )
        created = [
            tc
            for item in selected_items
            if (tc := self._adopt_test_case(draft, item)) is not None
        ]
        if not created:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="草稿载荷中没有合法的用例条目",
            )
        # Assign formal ids before the receipt references them.
        await self.db.flush()
        receipt = DraftAdoption(
            draft_id=draft_id,
            operation_id=operation_id,
            request_hash=request_hash,
            decision=True,
            decided_by=principal.user.id,
            created_case_ids=[str(tc.id) for tc in created],
        )
        self.db.add(receipt)
        all_item_ids = [
            str(item.get("item_id"))
            for item in (draft.payload.get("test_cases") or [])
            if isinstance(item, dict) and item.get("item_id")
        ]
        selected_set = {
            str(item.get("item_id"))
            for item in selected_items
            if isinstance(item, dict) and item.get("item_id")
        }
        modified = was_edited or selection_reduced
        await record_decision(
            self.db,
            subject_type="test_case_draft",
            subject_id=draft_id,
            decision=(
                AIDecisionType.modified.value
                if modified
                else AIDecisionType.accepted.value
            ),
            user_id=principal.user.id,
            note=json.dumps(
                {
                    "selected_item_ids": sorted(selected_set),
                    "unselected_item_ids": sorted(
                        set(all_item_ids) - selected_set
                    ),
                },
                ensure_ascii=False,
            )
            if item_ids is not None
            else None,
            project_id=draft.project_id,
            generation_batch_id=draft.id,
            task_type="test_case_draft",
            prompt_version=draft.prompt_version,
            generated_at=draft.created_at,
        )
        await self.db.flush()
        await self.db.refresh(draft)
        return DraftAdoptResponse(
            draft_id=draft_id,
            adopted_case_ids=[tc.id for tc in created],
            receipt_id=receipt.id,
            replayed=False,
        )

    async def reject_draft(
        self,
        principal: WorkItemPrincipal,
        draft_id: uuid.UUID,
        feedback: str | None,
        *,
        operation_id: str | None = None,
        expected_revision: int | None = None,
        request_hash: str | None = None,
    ) -> TestCaseDraft:
        draft = await self.get_draft(principal, draft_id)
        await ensure_project_permission(
            self.db,
            principal.user,
            draft.project_id,
            PermissionResource.testing,
            PermissionAction.edit,
        )
        if operation_id and request_hash:
            replay = await self._replay_receipt(draft_id, operation_id, request_hash)
            if replay is not None:
                draft = await self.db.get(TestCaseDraft, draft_id)
                assert draft is not None
                return draft
        if draft.accepted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="草稿已被处理，不能重复采纳或拒绝",
            )
        draft = await self._claim_undecided_draft(
            draft_id,
            accept=False,
            feedback=feedback,
            expected_revision=expected_revision,
        )
        receipt = DraftAdoption(
            draft_id=draft_id,
            operation_id=operation_id,
            request_hash=request_hash,
            decision=False,
            decided_by=principal.user.id,
            feedback=feedback,
        )
        self.db.add(receipt)
        await record_decision(
            self.db,
            subject_type="test_case_draft",
            subject_id=draft_id,
            decision=AIDecisionType.rejected.value,
            user_id=principal.user.id,
            note=feedback,
            project_id=draft.project_id,
            generation_batch_id=draft.id,
            task_type="test_case_draft",
            prompt_version=draft.prompt_version,
            generated_at=draft.created_at,
        )
        await self.db.flush()
        await self.db.refresh(draft)
        return draft
