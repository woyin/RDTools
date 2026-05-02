"""Workflow transition router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.workflows.schemas import (
    WorkflowTemplateRequest,
    WorkflowTransitionCreate,
    WorkflowTransitionResponse,
    WorkflowTransitionUpdate,
)

router = APIRouter(prefix="/workflows", tags=["工作流管理"])

WORKFLOW_TEMPLATES: dict[WorkflowEntityType, list[dict]] = {
    WorkflowEntityType.requirement: [
        {"name": "提交评审", "from_status": "draft", "to_status": "under_review", "role_required": "member", "guard_description": "需求描述和验收标准已填写"},
        {"name": "批准需求", "from_status": "under_review", "to_status": "approved", "role_required": "admin", "guard_description": "评审意见已处理"},
        {"name": "验证完成", "from_status": "implemented", "to_status": "verified", "role_required": "tester", "guard_description": "关联测试通过"},
    ],
    WorkflowEntityType.issue: [
        {"name": "完成分诊", "from_status": "open", "to_status": "triaged", "role_required": "member", "guard_description": "优先级、负责人和影响范围已确认"},
        {"name": "开始处理", "from_status": "triaged", "to_status": "in_progress", "role_required": "member"},
        {"name": "解决问题", "from_status": "in_review", "to_status": "resolved", "role_required": "tester", "guard_description": "修复验证通过"},
    ],
    WorkflowEntityType.test_run: [
        {"name": "开始执行", "from_status": "planned", "to_status": "in_progress", "role_required": "tester"},
        {"name": "完成执行", "from_status": "in_progress", "to_status": "completed", "role_required": "tester", "guard_description": "无阻塞结果，失败项已建 Issue"},
    ],
    WorkflowEntityType.release: [
        {"name": "进入发布准备", "from_status": "in_progress", "to_status": "ready", "role_required": "admin", "guard_description": "测试运行和审批门禁通过"},
        {"name": "完成发布", "from_status": "ready", "to_status": "released", "role_required": "owner", "guard_description": "发布窗口确认，回滚方案齐备"},
    ],
    WorkflowEntityType.approval: [
        {"name": "审批通过", "from_status": "pending", "to_status": "approved", "role_required": "admin"},
        {"name": "审批拒绝", "from_status": "pending", "to_status": "rejected", "role_required": "admin"},
    ],
}


@router.get("/", response_model=list[WorkflowTransitionResponse])
async def list_workflow_transitions(
    project_id: uuid.UUID | None = None,
    entity_type: WorkflowEntityType | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(WorkflowTransition)
    if project_id:
        query = query.where(WorkflowTransition.project_id == project_id)
    if entity_type:
        query = query.where(WorkflowTransition.entity_type == entity_type.value)
    result = await db.execute(
        query.order_by(
            WorkflowTransition.entity_type,
            WorkflowTransition.sort_order,
            WorkflowTransition.created_at,
        )
    )
    return result.scalars().all()


@router.post("/", response_model=WorkflowTransitionResponse, status_code=status.HTTP_201_CREATED)
async def create_workflow_transition(
    data: WorkflowTransitionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.processes,
        PermissionAction.administer,
    )
    transition = WorkflowTransition(**data.model_dump())
    db.add(transition)
    await db.flush()
    await db.refresh(transition)
    return transition


@router.post("/from-template", response_model=list[WorkflowTransitionResponse])
async def create_workflow_template(
    data: WorkflowTemplateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.processes,
        PermissionAction.administer,
    )
    created = []
    for index, template in enumerate(WORKFLOW_TEMPLATES[data.entity_type]):
        transition = WorkflowTransition(
            project_id=data.project_id,
            entity_type=data.entity_type.value,
            sort_order=(index + 1) * 10,
            **template,
        )
        db.add(transition)
        created.append(transition)
    await db.flush()
    for transition in created:
        await db.refresh(transition)
    return created


@router.put("/{transition_id}", response_model=WorkflowTransitionResponse)
async def update_workflow_transition(
    transition_id: uuid.UUID,
    data: WorkflowTransitionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WorkflowTransition).where(WorkflowTransition.id == transition_id)
    )
    transition = result.scalar_one_or_none()
    if not transition:
        raise HTTPException(status_code=404, detail="工作流流转不存在")

    await ensure_project_permission(
        db,
        current_user,
        transition.project_id,
        PermissionResource.processes,
        PermissionAction.administer,
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(transition, field, value)
    await db.flush()
    await db.refresh(transition)
    return transition


@router.delete("/{transition_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_transition(
    transition_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WorkflowTransition).where(WorkflowTransition.id == transition_id)
    )
    transition = result.scalar_one_or_none()
    if not transition:
        raise HTTPException(status_code=404, detail="工作流流转不存在")
    await ensure_project_permission(
        db,
        current_user,
        transition.project_id,
        PermissionResource.processes,
        PermissionAction.administer,
    )
    await db.delete(transition)
    await db.flush()
