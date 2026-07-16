"""Approval and governance router."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.approvals.schemas import (
    ApprovalAIReviewRequest,
    ApprovalCreate,
    ApprovalDecision,
    ApprovalResponse,
    ApprovalUpdate,
)
from app.approvals.service import ApprovalService
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.approval import ApprovalStatus
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/approvals", tags=["审批管理"])


@router.get("/", response_model=list[ApprovalResponse])
async def list_approvals(
    project_id: uuid.UUID | None = None,
    status_filter: ApprovalStatus | None = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ApprovalService(db)
    return await service.list_approvals(
        project_id=project_id,
        status_filter=status_filter.value if status_filter else None,
    )


@router.get("/{approval_id}", response_model=ApprovalResponse)
async def get_approval(
    approval_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ApprovalService(db)
    return await service.get_approval(approval_id)


@router.post("/", response_model=ApprovalResponse, status_code=status.HTTP_201_CREATED)
async def create_approval(
    data: ApprovalCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.approvals,
        PermissionAction.create,
    )
    service = ApprovalService(db)
    return await service.create_approval(data, requester_id=current_user.id)


@router.put("/{approval_id}", response_model=ApprovalResponse)
async def update_approval(
    approval_id: uuid.UUID,
    data: ApprovalUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ApprovalService(db)
    approval = await service.get_approval(approval_id)

    await ensure_project_permission(
        db,
        current_user,
        approval.project_id,
        PermissionResource.approvals,
        PermissionAction.edit,
    )
    return await service.update_approval(approval_id, data)


@router.post("/{approval_id}/decision", response_model=ApprovalResponse)
async def decide_approval(
    approval_id: uuid.UUID,
    data: ApprovalDecision,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ApprovalService(db)
    approval = await service.get_approval(approval_id)

    await ensure_project_permission(
        db,
        current_user,
        approval.project_id,
        PermissionResource.approvals,
        PermissionAction.approve,
    )
    return await service.decide_approval(approval_id, data, current_user)


@router.delete("/{approval_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_approval(
    approval_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ApprovalService(db)
    approval = await service.get_approval(approval_id)

    await ensure_project_permission(
        db,
        current_user,
        approval.project_id,
        PermissionResource.approvals,
        PermissionAction.delete,
    )
    await service.delete_approval(approval_id)


@router.post("/{approval_id}/ai-review")
async def ai_review_approval(
    approval_id: uuid.UUID,
    request: ApprovalAIReviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    service = ApprovalService(db)
    review, _ = await service.ai_review_approval(approval_id, request, ai_service)
    return {"approval_id": approval_id, "review": review}
