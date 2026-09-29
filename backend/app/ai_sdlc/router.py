"""AI SDLC Orchestrator API."""

import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_sdlc.schemas import (
    AISDLCPlanResponse,
    AISDLCRequest,
    SDLCDraftAdoptResponse,
    SDLCPersistentDraftCreate,
    SDLCPersistentDraftResponse,
    SDLCPersistentDraftUpdate,
)
from app.ai_sdlc.service import (
    adopt_persistent_sdlc_draft,
    apply_sdlc_plan,
    build_sdlc_plan,
    create_persistent_sdlc_draft,
    ensure_project_exists,
    format_sdlc_draft_response,
    get_persistent_sdlc_draft,
    list_persistent_sdlc_drafts,
    update_persistent_sdlc_draft,
)
from app.ai.drafts.schemas import AIDraftDecisionRequest
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.work_items.access import WorkItemPrincipal

router = APIRouter(prefix="/ai-sdlc", tags=["AI SDLC 编排"])


@router.post("/preview", response_model=AISDLCPlanResponse)
async def preview_sdlc_plan(
    request: AISDLCRequest,
    persist: bool = Query(default=False, description="是否同时生成可持久化保存的草稿"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, request.project_id, PermissionResource.projects, PermissionAction.edit
    )
    await ensure_project_exists(db, request.project_id)
    plan = build_sdlc_plan(request)
    if persist:
        principal = WorkItemPrincipal.from_request(current_user)
        draft = await create_persistent_sdlc_draft(
            db, principal, request.project_id, request.raw_text
        )
        plan.draft_id = draft.id
        plan.revision = draft.revision
        plan.generation_mode = draft.generation_mode
    return plan


@router.post("/drafts", response_model=SDLCPersistentDraftResponse, status_code=status.HTTP_201_CREATED)
async def create_sdlc_draft_endpoint(
    request: SDLCPersistentDraftCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    draft = await create_persistent_sdlc_draft(
        db, principal, request.project_id, request.raw_text
    )
    return format_sdlc_draft_response(draft)


@router.get("/drafts/{draft_id}", response_model=SDLCPersistentDraftResponse)
async def get_sdlc_draft_endpoint(
    draft_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    draft = await get_persistent_sdlc_draft(db, principal, draft_id)
    return format_sdlc_draft_response(draft)


@router.put("/drafts/{draft_id}", response_model=SDLCPersistentDraftResponse)
async def update_sdlc_draft_endpoint(
    draft_id: uuid.UUID,
    body: SDLCPersistentDraftUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    draft = await update_persistent_sdlc_draft(db, principal, draft_id, body)
    return format_sdlc_draft_response(draft)


@router.get("/drafts", response_model=list[SDLCPersistentDraftResponse])
async def list_sdlc_drafts_endpoint(
    project_id: uuid.UUID | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    drafts = await list_persistent_sdlc_drafts(db, principal, project_id=project_id)
    return [format_sdlc_draft_response(d) for d in drafts]


@router.post(
    "/drafts/{draft_id}/adopt",
    response_model=SDLCDraftAdoptResponse,
    status_code=status.HTTP_200_OK,
)
async def adopt_sdlc_draft_endpoint(
    draft_id: uuid.UUID,
    body: AIDraftDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    result = await adopt_persistent_sdlc_draft(db, principal, draft_id, body)

    created_raw = result.get("created", [])
    created_wi_ids: list[uuid.UUID] = []
    created_req_ids: list[uuid.UUID] = []
    created_tc_ids: list[uuid.UUID] = []

    for item in created_raw:
        if isinstance(item, dict):
            kind = item.get("kind")
            raw_id = item.get("id")
            if raw_id:
                uid = uuid.UUID(str(raw_id))
                if kind == "work_item":
                    # JR-M08: requirement-kind work items are both the work
                    # items and the "requirements" of the adoption receipt.
                    created_wi_ids.append(uid)
                    created_req_ids.append(uid)
                elif kind == "requirement":
                    # Legacy receipts may still carry requirement records.
                    created_req_ids.append(uid)
                elif kind == "test_case":
                    created_tc_ids.append(uid)
        elif isinstance(item, (str, uuid.UUID)):
            uid = uuid.UUID(str(item))
            created_req_ids.append(uid)

    return SDLCDraftAdoptResponse(
        draft_id=draft_id,
        receipt_id=result.get("receipt_id"),
        replayed=bool(result.get("replayed")),
        decision=body.decision,
        created_work_item_ids=created_wi_ids,
        created_requirement_ids=created_req_ids,
        created_test_case_ids=created_tc_ids,
    )


@router.post("/apply", response_model=AISDLCPlanResponse, status_code=status.HTTP_201_CREATED, deprecated=True)
async def apply_sdlc_plan_endpoint(
    request: AISDLCRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """旧 raw_text apply 接口（已弃用，D18 阶段迁移）：请改用版本化草稿流 POST /ai-sdlc/drafts 及 POST /ai-sdlc/drafts/{id}/adopt。"""
    await ensure_project_permission(
        db, current_user, request.project_id, PermissionResource.projects, PermissionAction.edit
    )
    return await apply_sdlc_plan(db, current_user, request)

