"""Test case service layer, including the AI Draft lifecycle.

An AI Draft (TestCaseDraft) is a candidate set of test cases awaiting human
review; adopting it is the only path by which generated content becomes
formal TestCase records.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.core.base_crud import crud_service, not_found_error
from app.models.requirement import Requirement
from app.models.test_case import TestCase
from app.models.test_case_draft import TestCaseDraft
from app.models.work_item import WorkItem
from app.testing.schemas import (
    DraftAdoptResponse,
    TestCaseCreate,
    TestCaseUpdate,
)


class TestCaseService:

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._crud = crud_service(TestCase, db)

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
        requirement = await self.db.get(Requirement, requirement_id)
        if not requirement:
            raise not_found_error("需求")
        result = await self.db.execute(
            select(TestCase).where(TestCase.requirement_id == requirement_id)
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

    async def _load_generation_source(
        self,
        requirement_id: uuid.UUID | None,
        work_item_id: uuid.UUID | None,
    ) -> tuple[str, str, uuid.UUID]:
        """Resolve the source record and return (title, description, project_id)."""
        if work_item_id:
            work_item = await self.db.get(WorkItem, work_item_id)
            if not work_item:
                raise not_found_error("事项")
            if work_item.project_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="事项未关联项目",
                )
            return (
                work_item.title,
                work_item.description or work_item.acceptance_criteria or "",
                work_item.project_id,
            )
        if requirement_id:
            requirement = await self.db.get(Requirement, requirement_id)
            if not requirement:
                raise not_found_error("需求")
            return (
                requirement.title,
                requirement.description or requirement.acceptance_criteria or "",
                requirement.project_id,
            )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="必须提供 requirement_id 或 work_item_id",
        )

    async def generate_draft(
        self,
        requirement_id: uuid.UUID | None,
        work_item_id: uuid.UUID | None,
        test_type: str,
        current_user_id: uuid.UUID,
        ai_service: AIService,
    ) -> TestCaseDraft:
        source_title, source_description, project_id = await self._load_generation_source(
            requirement_id, work_item_id
        )
        payload = await ai_service.generate_test_cases(
            text=f"{source_title}\n{source_description}",
            test_type=test_type,
        )
        if not isinstance(payload, dict):
            payload = {"raw_response": str(payload)}
        draft = TestCaseDraft(
            project_id=project_id,
            requirement_id=requirement_id,
            work_item_id=work_item_id,
            suggested_by=current_user_id,
            test_type=test_type,
            payload=payload,
        )
        self.db.add(draft)
        await self.db.flush()
        await self.db.refresh(draft)
        return draft

    async def list_drafts(
        self,
        project_id: uuid.UUID | None = None,
        pending_only: bool = True,
        skip: int = 0,
        limit: int = 50,
    ) -> list[TestCaseDraft]:
        query = select(TestCaseDraft)
        if project_id:
            query = query.where(TestCaseDraft.project_id == project_id)
        if pending_only:
            query = query.where(TestCaseDraft.accepted.is_(None))
        query = query.order_by(TestCaseDraft.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_draft(self, draft_id: uuid.UUID) -> TestCaseDraft:
        draft = await self.db.get(TestCaseDraft, draft_id)
        if not draft:
            raise not_found_error("用例草稿")
        return draft

    def _adopt_test_case(self, draft: TestCaseDraft, item: dict) -> TestCase | None:
        """Build one TestCase from a draft item; None for malformed entries."""
        if not isinstance(item, dict) or not item.get("title"):
            return None
        test_case = TestCase(
            project_id=draft.project_id,
            requirement_id=draft.requirement_id,
            work_item_id=draft.work_item_id,
            title=str(item["title"])[:500],
            steps=item.get("steps"),
            expected_result=item.get("expected") or item.get("expected_result"),
            type=draft.test_type,
            status="ready",
            ai_generated=True,
        )
        self.db.add(test_case)
        return test_case

    async def adopt_draft(self, draft_id: uuid.UUID) -> DraftAdoptResponse:
        draft = await self.get_draft(draft_id)
        if draft.accepted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="草稿已被处理，不能重复采纳或拒绝",
            )
        raw_cases = draft.payload.get("test_cases") if isinstance(draft.payload, dict) else None
        if not isinstance(raw_cases, list) or not raw_cases:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="草稿载荷中没有可用的用例，请重新生成",
            )
        created = [tc for item in raw_cases if (tc := self._adopt_test_case(draft, item)) is not None]
        if not created:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="草稿载荷中没有合法的用例条目",
            )
        draft.accepted = True
        await self.db.flush()
        await self.db.refresh(draft)
        return DraftAdoptResponse(
            draft_id=draft.id,
            adopted_case_ids=[tc.id for tc in created],
        )

    async def reject_draft(self, draft_id: uuid.UUID, feedback: str | None) -> TestCaseDraft:
        draft = await self.get_draft(draft_id)
        if draft.accepted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="草稿已被处理，不能重复采纳或拒绝",
            )
        draft.accepted = False
        draft.feedback = feedback
        await self.db.flush()
        await self.db.refresh(draft)
        return draft
