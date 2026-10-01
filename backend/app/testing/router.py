"""TestCase router: CRUD plus the AI Draft lifecycle for generated cases."""

import hashlib
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.entity_text import resolve_requirement_work_item_id
from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.testing.schemas import (
    DraftAdoptRequest,
    DraftEditRequest,
    DraftAdoptResponse,
    DraftRejectRequest,
    TestCaseCreate,
    TestCaseDraftResponse,
    TestCaseGenerateRequest,
    TestCaseResponse,
    TestCaseUpdate,
)
from app.testing.service import TestCaseService

router = APIRouter(prefix="/test-cases", tags=["测试管理"])


def _decision_request_hash(
    draft_id: uuid.UUID,
    decision: str,
    feedback: str | None,
    expected_revision: int | None,
    item_ids: list[str] | None = None,
) -> str:
    """Content hash of a decision request for receipt idempotency."""
    payload = json.dumps(
        {
            "draft_id": str(draft_id),
            "decision": decision,
            "feedback": feedback or "",
            "expected_revision": expected_revision,
            "item_ids": sorted(item_ids) if item_ids else None,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_test_case_service(db: AsyncSession = Depends(get_db)) -> TestCaseService:
    return TestCaseService(db)


@router.get("/", response_model=list[TestCaseResponse])
async def list_test_cases(
    project_id: uuid.UUID | None = None,
    work_item_id: uuid.UUID | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.testing,
            PermissionAction.view,
        )
    return await service.list_test_cases(
        project_id=project_id, work_item_id=work_item_id, skip=skip, limit=limit
    )


@router.get("/by-requirement/{requirement_id}", response_model=list[TestCaseResponse])
async def get_test_cases_by_requirement(
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    # JR-M08: the id may be a work item id or a pre-merge requirement id.
    resolved_id = await resolve_requirement_work_item_id(db, str(requirement_id))
    if resolved_id is None:
        raise HTTPException(status_code=404, detail="需求不存在")
    source_item = await db.get(WorkItem, resolved_id)
    if source_item is None or source_item.project_id is None:
        raise HTTPException(status_code=404, detail="需求不存在")
    await ensure_project_permission(
        db,
        current_user,
        source_item.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    return await service.list_by_requirement(requirement_id)


@router.get("/by-work-item/{work_item_id}", response_model=list[TestCaseResponse])
async def get_test_cases_by_work_item(
    work_item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    return await service.list_by_work_item(work_item_id)


# ----------------------------------------------------------------------
# AI Draft endpoints (registered before /{test_case_id} so the static
# "drafts" segment is not captured by the UUID path parameter).
# ----------------------------------------------------------------------


@router.post(
    "/drafts/generate",
    response_model=TestCaseDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
async def generate_test_case_draft(
    request: TestCaseGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
    ai_service: AIService = Depends(get_ai_service),
):
    return await service.generate_draft(
        WorkItemPrincipal.from_request(current_user),
        requirement_id=request.requirement_id,
        work_item_id=request.work_item_id,
        test_type=request.test_type.value,
        ai_service=ai_service,
        acceptance_item_ids=request.acceptance_item_ids,
    )


@router.get("/drafts", response_model=list[TestCaseDraftResponse])
async def list_test_case_drafts(
    project_id: uuid.UUID | None = None,
    pending_only: bool = True,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    return await service.list_drafts(
        WorkItemPrincipal.from_request(current_user),
        project_id=project_id,
        pending_only=pending_only,
        skip=skip,
        limit=limit,
    )


@router.get("/drafts/{draft_id}", response_model=TestCaseDraftResponse)
async def get_test_case_draft(
    draft_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    """Single-draft read; visibility matches the list endpoint exactly."""
    return await service.get_draft(
        WorkItemPrincipal.from_request(current_user), draft_id
    )


@router.put("/drafts/{draft_id}", response_model=TestCaseDraftResponse)
async def edit_test_case_draft(
    draft_id: uuid.UUID,
    data: DraftEditRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    return await service.edit_draft(
        WorkItemPrincipal.from_request(current_user), draft_id, data
    )


@router.post("/drafts/{draft_id}/adopt", response_model=DraftAdoptResponse)
async def adopt_test_case_draft(
    draft_id: uuid.UUID,
    data: DraftAdoptRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    decision = data or DraftAdoptRequest()
    return await service.adopt_draft(
        WorkItemPrincipal.from_request(current_user),
        draft_id,
        operation_id=decision.operation_id,
        expected_revision=decision.expected_revision,
        request_hash=_decision_request_hash(
            draft_id, "adopt", None, decision.expected_revision, decision.item_ids
        ),
        item_ids=decision.item_ids,
    )


@router.post("/drafts/{draft_id}/reject", response_model=TestCaseDraftResponse)
async def reject_test_case_draft(
    draft_id: uuid.UUID,
    data: DraftRejectRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    return await service.reject_draft(
        WorkItemPrincipal.from_request(current_user),
        draft_id,
        data.feedback,
        operation_id=data.operation_id,
        expected_revision=data.expected_revision,
        request_hash=_decision_request_hash(draft_id, "reject", data.feedback, data.expected_revision),
    )


@router.get("/{test_case_id}", response_model=TestCaseResponse)
async def get_test_case(
    test_case_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    test_case = await service.get_test_case(test_case_id)
    await ensure_project_permission(
        db,
        current_user,
        test_case.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    return test_case


@router.post("/", response_model=TestCaseResponse, status_code=status.HTTP_201_CREATED)
async def create_test_case(
    data: TestCaseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.testing,
        PermissionAction.create,
    )
    return await service.create_test_case(data)


@router.put("/{test_case_id}", response_model=TestCaseResponse)
async def update_test_case(
    test_case_id: uuid.UUID,
    data: TestCaseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    test_case = await service.get_test_case(test_case_id)
    await ensure_project_permission(
        db,
        current_user,
        test_case.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
    return await service.update_test_case(test_case_id, data)


@router.delete("/{test_case_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_case(
    test_case_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestCaseService = Depends(get_test_case_service),
):
    test_case = await service.get_test_case(test_case_id)
    await ensure_project_permission(
        db,
        current_user,
        test_case.project_id,
        PermissionResource.testing,
        PermissionAction.delete,
    )
    await service.delete_test_case(test_case_id)
