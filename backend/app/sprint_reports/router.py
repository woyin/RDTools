"""Sprint reports router: burndown, burnup, velocity, cumulative flow."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.sprint_reports.schemas import (
    BurndownData,
    BurnupData,
    CumulativeFlowData,
    VelocityData,
)
from app.sprint_reports.service import SprintReportService

router = APIRouter(prefix="/sprints", tags=["迭代报告"])


@router.get("/{sprint_id}/burndown", response_model=BurndownData)
async def get_burndown(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get burndown chart data for a sprint."""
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
    svc = SprintReportService(db)
    try:
        return await svc.get_burnup(sprint_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/projects/{project_id}/velocity", response_model=VelocityData)
async def get_velocity(
    project_id: uuid.UUID,
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get velocity chart data across sprints for a project."""
    svc = SprintReportService(db)
    return await svc.get_velocity(project_id, limit)


@router.get("/{sprint_id}/cumulative-flow", response_model=CumulativeFlowData)
async def get_cumulative_flow(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get cumulative flow chart data for a sprint."""
    svc = SprintReportService(db)
    try:
        return await svc.get_cumulative_flow(sprint_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
