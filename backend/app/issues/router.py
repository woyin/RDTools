"""Issue tracking router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.issues.schemas import (
    IssueCreate,
    IssueResponse,
    IssueStatusUpdate,
    IssueTriageRequest,
    IssueUpdate,
)
from app.issues.service import IssueService
from app.models.issue import IssuePriority, IssueStatus, IssueType
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/issues", tags=["Issue 管理"])


@router.get("/", response_model=list[IssueResponse])
async def list_issues(
    project_id: uuid.UUID | None = None,
    issue_type: IssueType | None = None,
    status_filter: IssueStatus | None = Query(None, alias="status"),
    priority: IssuePriority | None = None,
    assignee_id: uuid.UUID | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id is None:
        raise HTTPException(status_code=400, detail="project_id 必填")
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.issues,
            PermissionAction.view,
        )
    service = IssueService(db)
    return await service.list_issues(
        project_id=project_id,
        issue_type=issue_type.value if issue_type else None,
        status_filter=status_filter.value if status_filter else None,
        priority=priority.value if priority else None,
        assignee_id=assignee_id,
        skip=skip,
        limit=limit,
    )


@router.get("/{issue_id}", response_model=IssueResponse)
async def get_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = IssueService(db)
    issue = await service.get_issue(issue_id)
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
    service = IssueService(db)
    return await service.create_issue(data, reporter_id=current_user.id)


@router.put("/{issue_id}", response_model=IssueResponse)
async def update_issue(
    issue_id: uuid.UUID,
    data: IssueUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = IssueService(db)
    issue = await service.get_issue(issue_id)

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.edit,
    )
    return await service.update_issue(issue_id, data, current_user)


@router.patch("/{issue_id}/status", response_model=IssueResponse)
async def update_issue_status(
    issue_id: uuid.UUID,
    data: IssueStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = IssueService(db)
    issue = await service.get_issue(issue_id)

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.edit,
    )
    return await service.update_status(issue_id, data, current_user)


@router.delete("/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = IssueService(db)
    issue = await service.get_issue(issue_id)

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.delete,
    )
    await service.delete_issue(issue_id)


@router.post("/{issue_id}/triage")
async def triage_issue(
    issue_id: uuid.UUID,
    request: IssueTriageRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    service = IssueService(db)
    issue = await service.get_issue(issue_id)

    await ensure_project_permission(
        db,
        current_user,
        issue.project_id,
        PermissionResource.issues,
        PermissionAction.edit,
    )
    triage, updated_issue = await service.triage_issue(issue_id, request, current_user, ai_service)
    return {"issue_id": issue_id, "triage": triage, "issue": updated_issue}
