"""PM Assessment router: HTTP mapping only (use cases live in service).

Provides endpoints for template management, assessment records, automated
scoring, manual score override, PM ranking, and the dashboard summary.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.pm_assessment import AssessmentStatus
from app.models.user import User, UserRole
from app.pm_assessment.schemas import (
    AutoScoreRequest,
    AutoScoreResponse,
    DimensionCreate,
    DimensionResponse,
    DimensionScoreResponse,
    DimensionUpdate,
    ManualScoreInput,
    PMRankingItem,
    PMRankingResponse,
    RecordCreate,
    RecordResponse,
    RecordUpdate,
    TemplateCreate,
    TemplateResponse,
    TemplateUpdate,
)
from app.pm_assessment.service import (
    PMAssessmentService,
    dimension_score_dict,
    enrich_record,
)

router = APIRouter(prefix="/pm-assessment", tags=["项目经理考核"])


def _require_admin(user: User) -> None:
    if user.role != UserRole.admin.value:
        raise HTTPException(status_code=403, detail="仅管理员可操作考核模板")


def _svc(db: AsyncSession) -> PMAssessmentService:
    return PMAssessmentService(db)


# ===========================================================================
# Templates
# ===========================================================================

@router.get("/templates", response_model=list[TemplateResponse])
async def list_templates(
    active_only: bool = Query(False),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List all assessment templates."""
    return await _svc(db).list_templates(active_only=active_only, skip=skip, limit=limit)


@router.post("/templates", response_model=TemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_template(
    data: TemplateCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Create a new assessment template."""
    _require_admin(_user)
    dims = [d.model_dump() for d in data.dimensions] if data.dimensions else None
    return await _svc(db).create_template(
        name=data.name,
        description=data.description,
        period_type=data.period_type,
        dimensions_data=dims,
    )


@router.post("/templates/default", response_model=TemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_default_template(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Create the default PM assessment template with standard dimensions."""
    _require_admin(_user)
    existing = await _svc(db).get_default_template()
    if existing:
        return existing
    return await _svc(db).create_default_template()


@router.get("/templates/{template_id}", response_model=TemplateResponse)
async def get_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await _svc(db).load_template(template_id)


@router.put("/templates/{template_id}", response_model=TemplateResponse)
async def update_template(
    template_id: uuid.UUID,
    data: TemplateUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    _require_admin(_user)
    return await _svc(db).update_template(template_id, data.model_dump(exclude_unset=True))


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    _require_admin(_user)
    await _svc(db).delete_template(template_id)


# ---------------------------------------------------------------------------
# Dimensions within a template
# ---------------------------------------------------------------------------

@router.post(
    "/templates/{template_id}/dimensions",
    response_model=DimensionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_dimension(
    template_id: uuid.UUID,
    data: DimensionCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    _require_admin(_user)
    return await _svc(db).add_dimension(template_id, data.model_dump())


@router.put(
    "/templates/{template_id}/dimensions/{dimension_id}",
    response_model=DimensionResponse,
)
async def update_dimension(
    template_id: uuid.UUID,
    dimension_id: uuid.UUID,
    data: DimensionUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    _require_admin(_user)
    return await _svc(db).update_dimension(
        template_id, dimension_id, data.model_dump(exclude_unset=True)
    )


@router.delete(
    "/templates/{template_id}/dimensions/{dimension_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_dimension(
    template_id: uuid.UUID,
    dimension_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    _require_admin(_user)
    await _svc(db).delete_dimension(template_id, dimension_id)


# ===========================================================================
# Assessment Records
# ===========================================================================

@router.get("/records", response_model=list[RecordResponse])
async def list_records(
    project_id: uuid.UUID | None = None,
    pm_user_id: uuid.UUID | None = None,
    status_: AssessmentStatus | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List assessment records with optional filters."""
    if project_id:
        await ensure_project_permission(
            db, _user, project_id, PermissionResource.projects, PermissionAction.view
        )
    records = await _svc(db).list_records(
        project_id=project_id,
        pm_user_id=pm_user_id,
        status=status_.value if status_ else None,
        skip=skip,
        limit=limit,
    )
    return [enrich_record(r) for r in records]


@router.post("/records", response_model=RecordResponse, status_code=status.HTTP_201_CREATED)
async def create_record(
    data: RecordCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Create a new assessment record for a PM on a project."""
    await ensure_project_permission(
        db, _user, data.project_id, PermissionResource.projects, PermissionAction.edit
    )
    try:
        record = await _svc(db).create_record(
            template_id=data.template_id,
            project_id=data.project_id,
            pm_user_id=data.pm_user_id,
            period_start=data.period_start,
            period_end=data.period_end,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return enrich_record(record)


@router.get("/records/{record_id}", response_model=RecordResponse)
async def get_record(
    record_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    record = await _svc(db).load_record(record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.view
    )
    return enrich_record(record)


@router.put("/records/{record_id}", response_model=RecordResponse)
async def update_record(
    record_id: uuid.UUID,
    data: RecordUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    record = await _svc(db).load_record(record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.edit
    )
    updated = await _svc(db).update_record(record_id, data.model_dump(exclude_unset=True))
    return enrich_record(updated)


@router.delete("/records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_record(
    record_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    record = await _svc(db).load_record(record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.delete
    )
    await _svc(db).delete_record(record_id)


# ---------------------------------------------------------------------------
# Auto-scoring
# ---------------------------------------------------------------------------

@router.post("/records/{record_id}/auto-score", response_model=AutoScoreResponse)
async def auto_score_record(
    record_id: uuid.UUID,
    body: AutoScoreRequest = AutoScoreRequest(),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Trigger automated scoring for a record based on project metrics data."""
    record = await _svc(db).load_record(record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.edit
    )
    try:
        record = await _svc(db).auto_score(record_id, days=body.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    enriched = enrich_record(record)
    return AutoScoreResponse(
        record_id=record.id,
        total_score=record.total_score or 0,
        level=record.level or "",
        dimension_scores=[DimensionScoreResponse(**ds) for ds in enriched["dimension_scores"]],
        auto_scored_at=record.auto_scored_at or "",
    )


# ---------------------------------------------------------------------------
# Manual score override
# ---------------------------------------------------------------------------

@router.put(
    "/records/{record_id}/dimensions/{dimension_id}/manual-score",
    response_model=DimensionScoreResponse,
)
async def set_manual_score(
    record_id: uuid.UUID,
    dimension_id: uuid.UUID,
    data: ManualScoreInput,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Override the auto-score for a dimension with a manual score."""
    record = await _svc(db).load_record(record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.edit
    )
    ds = await _svc(db).set_manual_score(
        record_id, dimension_id, data.model_dump(exclude_unset=True)
    )
    return DimensionScoreResponse(**dimension_score_dict(ds))


# ===========================================================================
# Ranking
# ===========================================================================

@router.get("/ranking", response_model=PMRankingResponse)
async def get_pm_ranking(
    period_start: str | None = None,
    period_end: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get PM ranking across all projects for a given period."""
    rankings = await _svc(db).get_pm_ranking(period_start=period_start, period_end=period_end)
    return PMRankingResponse(
        period_start=period_start,
        period_end=period_end,
        rankings=[PMRankingItem(**r) for r in rankings],
    )


# ===========================================================================
# Dashboard summary
# ===========================================================================

@router.get("/dashboard")
async def get_assessment_dashboard(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get assessment dashboard summary data."""
    if project_id:
        await ensure_project_permission(
            db, _user, project_id, PermissionResource.projects, PermissionAction.view
        )
    return await _svc(db).dashboard_summary(project_id=project_id)
