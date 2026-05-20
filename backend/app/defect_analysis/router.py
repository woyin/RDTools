"""Defect analysis router: metrics, trends, distributions."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.defect_analysis.schemas import DefectMetrics, DefectTrend, DefectDistribution
from app.defect_analysis.service import DefectAnalysisService

router = APIRouter(prefix="/defect-analysis", tags=["缺陷分析"])


@router.get("/projects/{project_id}/defect-metrics", response_model=DefectMetrics)
async def get_defect_metrics(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get defect metrics for a project."""
    svc = DefectAnalysisService(db)
    return await svc.get_metrics(project_id)


@router.get("/projects/{project_id}/defect-trend", response_model=DefectTrend)
async def get_defect_trend(
    project_id: uuid.UUID,
    days: int = 30,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get defect trend over the last N days."""
    svc = DefectAnalysisService(db)
    return await svc.get_trend(project_id, days)


@router.get("/projects/{project_id}/defect-distribution", response_model=DefectDistribution)
async def get_defect_distribution(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get defect distribution by severity, status, and assignee."""
    svc = DefectAnalysisService(db)
    return await svc.get_distribution(project_id)
