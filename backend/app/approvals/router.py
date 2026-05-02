"""Approval and governance router."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.automations.service import trigger_automations
from app.approvals.schemas import (
    ApprovalAIReviewRequest,
    ApprovalCreate,
    ApprovalDecision,
    ApprovalResponse,
    ApprovalUpdate,
)
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.core.workflows import ensure_workflow_transition
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.workflow import WorkflowEntityType

router = APIRouter(prefix="/approvals", tags=["审批管理"])


@router.get("/", response_model=list[ApprovalResponse])
async def list_approvals(
    project_id: uuid.UUID | None = None,
    status_filter: ApprovalStatus | None = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(ApprovalRequest)
    if project_id:
        query = query.where(ApprovalRequest.project_id == project_id)
    if status_filter:
        query = query.where(ApprovalRequest.status == status_filter.value)
    result = await db.execute(query.order_by(ApprovalRequest.created_at.desc()))
    return result.scalars().all()


@router.get("/{approval_id}", response_model=ApprovalResponse)
async def get_approval(
    approval_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ApprovalRequest).where(ApprovalRequest.id == approval_id)
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="审批不存在")
    return approval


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
    approval = ApprovalRequest(**data.model_dump(), requester_id=current_user.id)
    db.add(approval)
    await db.flush()
    await db.refresh(approval)
    return approval


@router.put("/{approval_id}", response_model=ApprovalResponse)
async def update_approval(
    approval_id: uuid.UUID,
    data: ApprovalUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ApprovalRequest).where(ApprovalRequest.id == approval_id)
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="审批不存在")

    await ensure_project_permission(
        db,
        current_user,
        approval.project_id,
        PermissionResource.approvals,
        PermissionAction.edit,
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(approval, field, value)
    await db.flush()
    await db.refresh(approval)
    return approval


@router.post("/{approval_id}/decision", response_model=ApprovalResponse)
async def decide_approval(
    approval_id: uuid.UUID,
    data: ApprovalDecision,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.status not in {ApprovalStatus.approved, ApprovalStatus.rejected, ApprovalStatus.cancelled}:
        raise HTTPException(status_code=400, detail="审批决策状态无效")

    result = await db.execute(
        select(ApprovalRequest).where(ApprovalRequest.id == approval_id)
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="审批不存在")

    await ensure_project_permission(
        db,
        current_user,
        approval.project_id,
        PermissionResource.approvals,
        PermissionAction.approve,
    )
    await ensure_workflow_transition(
        db,
        current_user,
        approval.project_id,
        WorkflowEntityType.approval,
        approval.status,
        data.status.value,
    )
    await trigger_automations(
        db,
        approval.project_id,
        "approval_decided",
        f"approval:{approval.id}:{approval.status}->{data.status.value}",
        current_user.id,
    )
    approval.status = data.status.value
    approval.decision_notes = data.decision_notes
    approval.approver_id = current_user.id
    approval.decided_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(approval)
    return approval


@router.delete("/{approval_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_approval(
    approval_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ApprovalRequest).where(ApprovalRequest.id == approval_id)
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="审批不存在")

    await ensure_project_permission(
        db,
        current_user,
        approval.project_id,
        PermissionResource.approvals,
        PermissionAction.delete,
    )
    await db.delete(approval)
    await db.flush()


@router.post("/{approval_id}/ai-review")
async def ai_review_approval(
    approval_id: uuid.UUID,
    request: ApprovalAIReviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await db.execute(
        select(ApprovalRequest).where(ApprovalRequest.id == approval_id)
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="审批不存在")

    prompt = (
        "请为以下研发审批生成中文审查建议，包含是否建议通过、主要风险、"
        "审批人检查清单和补充材料建议。"
        f"\n是否包含风险：{request.include_risks}"
        f"\n是否包含检查清单：{request.include_checklist}"
        f"\n审批类型：{approval.entity_type}"
        f"\n标题：{approval.title}"
        f"\n描述：{approval.description or '无'}"
        f"\n当前状态：{approval.status}"
    )
    review = await ai_service.chat([{"role": "user", "content": prompt}])
    approval.ai_review = review
    await db.flush()
    return {"approval_id": approval_id, "review": review}
