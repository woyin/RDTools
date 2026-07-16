"""Sprint reports router: burndown, burnup, velocity, cumulative flow."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.sprint import Sprint
from app.models.user import User
from app.sprint_reports.schemas import (
    BurndownData,
    BurnupData,
    CumulativeFlowData,
    VelocityData,
)
from app.sprint_reports.service import SprintReportService

router = APIRouter(prefix="/sprints", tags=["迭代报告"])


async def _sprint_project_id(db: AsyncSession, sprint_id: uuid.UUID) -> uuid.UUID:
    sprint = await db.get(Sprint, sprint_id)
    if not sprint:
        raise HTTPException(status_code=404, detail="迭代不存在")
    return sprint.project_id

@router.get("/{sprint_id}/burndown", response_model=BurndownData)
async def get_burndown(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get burndown chart data for a sprint."""
    pid = await _sprint_project_id(db, sprint_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    svc = SprintReportService(db)
    try:
        return await svc.get_burndown(sprint_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{sprint_id}/burnup", response_model=BurnupData)
async def get_burnup(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get burnup chart data for a sprint."""
    pid = await _sprint_project_id(db, sprint_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    svc = SprintReportService(db)
    try:
        return await svc.get_burnup(sprint_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/projects/{project_id}/velocity", response_model=VelocityData)
async def get_velocity(
    project_id: uuid.UUID,
    limit: int = Query(10, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get velocity chart data across sprints for a project."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    svc = SprintReportService(db)
    return await svc.get_velocity(project_id, limit)


@router.get("/{sprint_id}/cumulative-flow", response_model=CumulativeFlowData)
async def get_cumulative_flow(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get cumulative flow chart data for a sprint."""
    pid = await _sprint_project_id(db, sprint_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    svc = SprintReportService(db)
    try:
        return await svc.get_cumulative_flow(sprint_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
