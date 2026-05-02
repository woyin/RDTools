"""Issue tracking router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.automations.service import trigger_automations
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.core.workflows import ensure_workflow_transition
from app.issues.schemas import (
    IssueCreate,
    IssueResponse,
    IssueStatusUpdate,
    IssueTriageRequest,
    IssueUpdate,
)
from app.models.issue import Issue, IssuePriority, IssueStatus, IssueType
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import Project
from app.models.user import User
from app.models.workflow import WorkflowEntityType

router = APIRouter(prefix="/issues", tags=["Issue 管理"])


async def _generate_issue_key(db: AsyncSession, project_id: uuid.UUID) -> str:
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    count_result = await db.execute(
        select(func.count(Issue.id)).where(Issue.project_id == project_id)
    )
    next_number = int(count_result.scalar_one() or 0) + 1
    return f"{project.key}-{next_number}"


@router.get("/", response_model=list[IssueResponse])
async def list_issues(
    project_id: uuid.UUID | None = None,
    issue_type: IssueType | None = None,
    status_filter: IssueStatus | None = Query(None, alias="status"),
    priority: IssuePriority | None = None,
    assignee_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.issues,
            PermissionAction.view,
        )
    query = select(Issue)
    if project_id:
        query = query.where(Issue.project_id == project_id)
    if issue_type:
        query = query.where(Issue.issue_type == issue_type.value)
    if status_filter:
        query = query.where(Issue.status == status_filter.value)
    if priority:
        query = query.where(Issue.priority == priority.value)
    if assignee_id:
        query = query.where(Issue.assignee_id == assignee_id)

    result = await db.execute(
        query.order_by(Issue.created_at.desc()).offset(skip).limit(limit)
    )
    return result.scalars().all()


@router.get("/{issue_id}", response_model=IssueResponse)
async def get_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue 不存在")
    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.view,
    )
    return issue


@router.post("/", response_model=IssueResponse, status_code=status.HTTP_201_CREATED)
async def create_issue(
    data: IssueCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.issues,
        PermissionAction.create,
    )
    issue_key = await _generate_issue_key(db, data.project_id)
    issue = Issue(
        **data.model_dump(),
        issue_key=issue_key,
        reporter_id=current_user.id,
    )
    db.add(issue)
    await db.flush()
    await db.refresh(issue)
    return issue


@router.put("/{issue_id}", response_model=IssueResponse)
async def update_issue(
    issue_id: uuid.UUID,
    data: IssueUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue 不存在")

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.edit,
    )
    update_data = data.model_dump(exclude_unset=True)
    if "status" in update_data:
        next_status = getattr(update_data["status"], "value", update_data["status"])
        await ensure_workflow_transition(
            db,
            current_user,
            issue.project_id,
            WorkflowEntityType.issue,
            issue.status,
            next_status,
        )
        await trigger_automations(
            db,
            issue.project_id,
            "status_changed",
            f"issue:{issue.id}:{issue.status}->{next_status}",
            current_user.id,
        )
    for field, value in update_data.items():
        setattr(issue, field, value)

    await db.flush()
    await db.refresh(issue)
    return issue


@router.patch("/{issue_id}/status", response_model=IssueResponse)
async def update_issue_status(
    issue_id: uuid.UUID,
    data: IssueStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue 不存在")

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.edit,
    )
    await ensure_workflow_transition(
        db,
        current_user,
        issue.project_id,
        WorkflowEntityType.issue,
        issue.status,
        data.status.value,
    )
    await trigger_automations(
        db,
        issue.project_id,
        "status_changed",
        f"issue:{issue.id}:{issue.status}->{data.status.value}",
        current_user.id,
    )
    issue.status = data.status.value
    await db.flush()
    await db.refresh(issue)
    return issue


@router.delete("/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue 不存在")

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.delete,
    )
    await db.delete(issue)
    await db.flush()


@router.post("/{issue_id}/triage")
async def triage_issue(
    issue_id: uuid.UUID,
    request: IssueTriageRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await db.execute(select(Issue).where(Issue.id == issue_id))
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue 不存在")

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.edit,
    )
    prompt = (
        "请对以下研发 Issue 进行中文 AI 分诊，输出优先级判断、可能根因、处理建议、"
        "负责人协作建议和风险。"
        f"\n是否包含修复计划：{request.include_fix_plan}"
        f"\n是否包含测试计划：{request.include_test_plan}"
        f"\n编号：{issue.issue_key}"
        f"\n类型：{issue.issue_type}"
        f"\n摘要：{issue.summary}"
        f"\n描述：{issue.description or '无'}"
        f"\n优先级：{issue.priority}"
        f"\n严重级别：{issue.severity or '未指定'}"
        f"\n环境：{issue.environment or '未指定'}"
        f"\n复现步骤：{issue.reproduction_steps or '未提供'}"
        f"\n验收标准：{issue.acceptance_criteria or '未提供'}"
    )
    triage = await ai_service.chat([{"role": "user", "content": prompt}])
    issue.ai_triage = triage
    if issue.status == IssueStatus.open.value:
        await ensure_workflow_transition(
            db,
            current_user,
            issue.project_id,
            WorkflowEntityType.issue,
            issue.status,
            IssueStatus.triaged.value,
        )
        await trigger_automations(
            db,
            issue.project_id,
            "status_changed",
            f"issue:{issue.id}:{issue.status}->{IssueStatus.triaged.value}",
            current_user.id,
        )
        issue.status = IssueStatus.triaged.value
    await db.flush()
    await db.refresh(issue)
    return {"issue_id": issue_id, "triage": triage, "issue": issue}
