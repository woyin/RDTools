"""Risk management router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.risks.schemas import (
    RiskAlertResponse,
    RiskDashboard,
)
from app.risks.service import RiskService

router = APIRouter(prefix="/projects", tags=["风险管理"])


def _serialize_risk(risk) -> dict:
    """Manually serialize a RiskAlert ORM object to a plain dict.

    This avoids SQLAlchemy async lazy-loading issues with
    ``from_attributes=True`` on relationship fields.
    """
    return {
        "id": risk.id,
        "project_id": risk.project_id,
        "risk_type": risk.risk_type,
        "severity": risk.severity,
        "title": risk.title,
        "description": risk.description,
        "evidence": risk.evidence,
        "suggested_action": risk.suggested_action,
        "status": risk.status,
        "acknowledged_by": risk.acknowledged_by,
        "created_at": risk.created_at,
        "updated_at": risk.updated_at,
    }


@router.get("/{project_id}/risks", response_model=list[RiskAlertResponse])
async def list_risks(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    svc = RiskService(db)
    risks = await svc.list_risks(project_id)
    return [_serialize_risk(r) for r in risks]


@router.post("/{project_id}/risk-dashboard", response_model=RiskDashboard)
async def risk_dashboard(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    svc = RiskService(db, ai_service=ai_service)
    # Run AI-based detection first
    await svc.detect_risks_from_sprints(project_id)
    dashboard_data = await svc.get_dashboard(project_id)

    # Serialize top_risks for the response model
    top_risks_response = [
        RiskAlertResponse.model_validate(_serialize_risk(r))
        for r in dashboard_data["top_risks"]
    ]
    return RiskDashboard(
        project_id=dashboard_data["project_id"],
        total_risks=dashboard_data["total_risks"],
        active_risks=dashboard_data["active_risks"],
        acknowledged_risks=dashboard_data["acknowledged_risks"],
        resolved_risks=dashboard_data["resolved_risks"],
        dismissed_risks=dashboard_data["dismissed_risks"],
        risks_by_severity=dashboard_data["risks_by_severity"],
        risks_by_type=dashboard_data["risks_by_type"],
        top_risks=top_risks_response,
    )


@router.put("/risks/{risk_id}/acknowledge", response_model=RiskAlertResponse)
async def acknowledge_risk(
    risk_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    svc = RiskService(db)
    risk = await svc.acknowledge_risk(risk_id, current_user.id)
    if risk:
        await ensure_project_permission(
            db, current_user, risk.project_id, PermissionResource.projects, PermissionAction.edit
        )
    if not risk:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Risk alert not found"
        )
    return _serialize_risk(risk)


@router.put("/risks/{risk_id}/dismiss", response_model=RiskAlertResponse)
async def dismiss_risk(
    risk_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    svc = RiskService(db)
    risk = await svc.dismiss_risk(risk_id)
    if not risk:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Risk alert not found"
        )
    await ensure_project_permission(
        db, current_user, risk.project_id, PermissionResource.projects, PermissionAction.edit
    )
    return _serialize_risk(risk)
