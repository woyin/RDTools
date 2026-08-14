"""PM Assessment router: templates CRUD, records CRUD, auto-scoring, ranking.

Provides endpoints for:
* Assessment template management (create, read, update, delete)
* Assessment dimension management within templates
* Assessment record management (create, read, update, delete)
* Automated scoring (trigger auto-score for a record)
* Manual score override per dimension
* PM ranking across projects
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.pm_assessment import (
    AssessmentDimension,
    AssessmentRecord,
    AssessmentStatus,
    AssessmentTemplate,
    DimensionScore,
)
from app.models.permission import PermissionAction, PermissionResource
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
from app.pm_assessment.service import PMAssessmentService

router = APIRouter(prefix="/pm-assessment", tags=["项目经理考核"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _load_template(db: AsyncSession, template_id: uuid.UUID) -> AssessmentTemplate:
    result = await db.execute(
        select(AssessmentTemplate).where(AssessmentTemplate.id == template_id)
    )
    tmpl = result.scalar_one_or_none()
    if not tmpl:
        raise HTTPException(status_code=404, detail="考核模板不存在")
    return tmpl

def _require_admin(user: User) -> None:
    if user.role != UserRole.admin.value:
        raise HTTPException(status_code=403, detail="仅管理员可操作考核模板")

async def _load_record(db: AsyncSession, record_id: uuid.UUID) -> AssessmentRecord:
    result = await db.execute(
        select(AssessmentRecord).where(AssessmentRecord.id == record_id)
    )
    rec = result.scalar_one_or_none()
    if not rec:
        raise HTTPException(status_code=404, detail="考核记录不存在")
    return rec


def _dimension_score_dict(ds) -> dict:
    """Serialize one dimension score, joining the dimension relation."""
    dim = ds.dimension
    return {
        "id": str(ds.id),
        "record_id": str(ds.record_id),
        "dimension_id": str(ds.dimension_id),
        "dimension_name": dim.name if dim else None,
        "dimension_category": dim.category if dim else None,
        "weight": dim.weight if dim else None,
        "score": ds.score,
        "max_score": ds.max_score,
        "auto_score": ds.auto_score,
        "manual_score": ds.manual_score,
        "evidence": ds.evidence,
        "comment": ds.comment,
        "created_at": ds.created_at.isoformat() if ds.created_at else None,
        "updated_at": ds.updated_at.isoformat() if ds.updated_at else None,
    }


def _enrich_record(record: AssessmentRecord) -> dict:
    """Convert an AssessmentRecord ORM object to enriched dict for response."""
    return {
        "id": str(record.id),
        "template_id": str(record.template_id),
        "project_id": str(record.project_id),
        "pm_user_id": str(record.pm_user_id),
        "status": record.status,
        "period_start": record.period_start,
        "period_end": record.period_end,
        "total_score": record.total_score,
        "max_score": record.max_score,
        "level": record.level,
        "comment": record.comment,
        "auto_scored_at": record.auto_scored_at,
        "dimension_scores": [_dimension_score_dict(ds) for ds in record.dimension_scores],
        "project_name": record.project.name if record.project else None,
        "pm_user_name": (record.pm_user.full_name or record.pm_user.username) if record.pm_user else None,
        "template_name": record.template.name if record.template else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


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
    query = select(AssessmentTemplate)
    if active_only:
        query = query.where(AssessmentTemplate.is_active == True)
    query = query.offset(skip).limit(limit).order_by(AssessmentTemplate.created_at.desc())
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/templates", response_model=TemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_template(
    data: TemplateCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Create a new assessment template."""
    _require_admin(_user)
    svc = PMAssessmentService(db)
    dims = [d.model_dump() for d in data.dimensions] if data.dimensions else None
    template = await svc.create_template(
        name=data.name,
        description=data.description,
        period_type=data.period_type,
        dimensions_data=dims,
    )
    return template


@router.post("/templates/default", response_model=TemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_default_template(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Create the default PM assessment template with standard dimensions."""
    _require_admin(_user)
    svc = PMAssessmentService(db)
    # Check if a default template already exists
    result = await db.execute(
        select(AssessmentTemplate).where(AssessmentTemplate.name == "项目经理考核标准模板")
    )
    existing = result.scalar_one_or_none()
    if existing:
        return existing
    template = await svc.create_default_template()
    return template


@router.get("/templates/{template_id}", response_model=TemplateResponse)
async def get_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await _load_template(db, template_id)


@router.put("/templates/{template_id}", response_model=TemplateResponse)
async def update_template(
    template_id: uuid.UUID,
    data: TemplateUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    _require_admin(_user)
    template = await _load_template(db, template_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(template, field, value)
    await db.flush()
    await db.refresh(template)
    return template


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    _require_admin(_user)
    template = await _load_template(db, template_id)
    await db.delete(template)
    await db.flush()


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
    await _load_template(db, template_id)
    dim = AssessmentDimension(template_id=template_id, **data.model_dump())
    db.add(dim)
    await db.flush()
    await db.refresh(dim)
    return dim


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
    result = await db.execute(
        select(AssessmentDimension).where(
            AssessmentDimension.id == dimension_id,
            AssessmentDimension.template_id == template_id,
        )
    )
    dim = result.scalar_one_or_none()
    if not dim:
        raise HTTPException(status_code=404, detail="维度不存在")
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(dim, field, value)
    await db.flush()
    await db.refresh(dim)
    return dim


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
    result = await db.execute(
        select(AssessmentDimension).where(
            AssessmentDimension.id == dimension_id,
            AssessmentDimension.template_id == template_id,
        )
    )
    dim = result.scalar_one_or_none()
    if not dim:
        raise HTTPException(status_code=404, detail="维度不存在")
    await db.delete(dim)
    await db.flush()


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
    query = select(AssessmentRecord)
    if project_id:
        await ensure_project_permission(
            db, _user, project_id, PermissionResource.projects, PermissionAction.view
        )
        query = query.where(AssessmentRecord.project_id == project_id)
    if pm_user_id:
        query = query.where(AssessmentRecord.pm_user_id == pm_user_id)
    if status_:
        query = query.where(AssessmentRecord.status == status_.value)

    query = query.offset(skip).limit(limit).order_by(AssessmentRecord.created_at.desc())
    result = await db.execute(query)
    records = result.scalars().all()
    return [_enrich_record(r) for r in records]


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
    svc = PMAssessmentService(db)
    try:
        record = await svc.create_record(
            template_id=data.template_id,
            project_id=data.project_id,
            pm_user_id=data.pm_user_id,
            period_start=data.period_start,
            period_end=data.period_end,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _enrich_record(record)


@router.get("/records/{record_id}", response_model=RecordResponse)
async def get_record(
    record_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    record = await _load_record(db, record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.view
    )
    return _enrich_record(record)


@router.put("/records/{record_id}", response_model=RecordResponse)
async def update_record(
    record_id: uuid.UUID,
    data: RecordUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    record = await _load_record(db, record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.edit
    )
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(record, field, getattr(value, "value", value) if hasattr(value, "value") else value)
    await db.flush()
    await db.refresh(record)
    return _enrich_record(record)


@router.delete("/records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_record(
    record_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    record = await _load_record(db, record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.delete
    )
    await db.delete(record)
    await db.flush()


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
    record = await _load_record(db, record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.edit
    )
    svc = PMAssessmentService(db)
    try:
        record = await svc.auto_score(record_id, days=body.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    enriched = _enrich_record(record)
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
    record = await _load_record(db, record_id)
    await ensure_project_permission(
        db, _user, record.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(DimensionScore).where(
            DimensionScore.record_id == record_id,
            DimensionScore.dimension_id == dimension_id,
        )
    )
    ds = result.scalar_one_or_none()
    if not ds:
        raise HTTPException(status_code=404, detail="维度评分记录不存在")

    ds.manual_score = data.manual_score
    ds.score = data.manual_score  # Manual score takes precedence
    ds.comment = data.comment
    await db.flush()
    await db.refresh(ds)

    dim = ds.dimension
    return DimensionScoreResponse(
        id=ds.id,
        record_id=ds.record_id,
        dimension_id=ds.dimension_id,
        dimension_name=dim.name if dim else None,
        dimension_category=dim.category if dim else None,
        weight=dim.weight if dim else None,
        score=ds.score,
        max_score=ds.max_score,
        auto_score=ds.auto_score,
        manual_score=ds.manual_score,
        evidence=ds.evidence,
        comment=ds.comment,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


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
    svc = PMAssessmentService(db)
    rankings = await svc.get_pm_ranking(period_start=period_start, period_end=period_end)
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
    # Count records by status
    status_query = select(
        AssessmentRecord.status,
        func.count(AssessmentRecord.id),
    ).group_by(AssessmentRecord.status)

    if project_id:
        await ensure_project_permission(
            db, _user, project_id, PermissionResource.projects, PermissionAction.view
        )
        status_query = status_query.where(AssessmentRecord.project_id == project_id)

    status_result = await db.execute(status_query)
    status_counts = {row[0]: row[1] for row in status_result.all()}

    # Average score by level
    level_query = select(
        AssessmentRecord.level,
        func.count(AssessmentRecord.id),
        func.avg(AssessmentRecord.total_score),
    ).where(
        AssessmentRecord.status == AssessmentStatus.completed.value,
    ).group_by(AssessmentRecord.level)

    if project_id:
        level_query = level_query.where(AssessmentRecord.project_id == project_id)

    level_result = await db.execute(level_query)
    level_distribution = [
        {"level": row[0], "count": row[1], "avg_score": round(row[2], 1) if row[2] else 0}
        for row in level_result.all()
    ]

    # Recent records
    recent_query = select(AssessmentRecord).order_by(AssessmentRecord.created_at.desc()).limit(5)
    if project_id:
        recent_query = recent_query.where(AssessmentRecord.project_id == project_id)
    recent_result = await db.execute(recent_query)
    recent_records = [_enrich_record(r) for r in recent_result.scalars().all()]

    return {
        "status_counts": status_counts,
        "level_distribution": level_distribution,
        "recent_records": recent_records,
    }
