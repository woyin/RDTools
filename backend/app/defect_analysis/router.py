"""Defect analysis router: metrics, trends, distributions."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.ai.service import AIService, get_ai_service
from app.defect_analysis.draft_schemas import (
    DefectRootCauseAdoptRequest,
    DefectRootCauseDraftCreate,
    DefectRootCauseDraftResponse,
)
from app.defect_analysis.root_cause_service import (
    adopt_defect_root_cause_draft,
    create_defect_root_cause_draft,
)
from app.defect_analysis.schemas import DefectDistribution, DefectMetrics, DefectTrend
from app.work_items.access import WorkItemPrincipal
from app.defect_analysis.service import DefectAnalysisService

router = APIRouter(prefix="/defect-analysis", tags=["缺陷分析"])


@router.get("/projects/{project_id}/defect-metrics", response_model=DefectMetrics)
async def get_defect_metrics(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get defect metrics for a project."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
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
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    svc = DefectAnalysisService(db)
    return await svc.get_trend(project_id, days)


@router.get("/projects/{project_id}/defect-distribution", response_model=DefectDistribution)
async def get_defect_distribution(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get defect distribution by severity, status, and assignee."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    svc = DefectAnalysisService(db)
    return await svc.get_distribution(project_id)


# --- D20: Evidence-linked Root Cause Drafts ---


@router.post("/root-cause-drafts", response_model=DefectRootCauseDraftResponse)
async def create_root_cause_draft_endpoint(
    data: DefectRootCauseDraftCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    principal = WorkItemPrincipal.from_request(current_user)
    return await create_defect_root_cause_draft(
        db,
        principal,
        work_item_id=data.work_item_id,
        logs=data.logs,
        steps_to_reproduce=data.steps_to_reproduce,
        ai_service=ai_service,
    )


@router.post("/root-cause-drafts/{draft_id}/adopt", response_model=dict)
async def adopt_root_cause_draft_endpoint(
    draft_id: uuid.UUID,
    data: DefectRootCauseAdoptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    return await adopt_defect_root_cause_draft(
        db,
        principal,
        draft_id,
        expected_revision=data.expected_revision,
        root_cause=data.root_cause,
        remediation_plan=data.remediation_plan,
    )
