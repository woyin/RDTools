"""Five Whys (五问法) router: analysis CRUD, why chain, corrective actions, AI assist."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.five_whys import (
    AnalysisParticipant,
    AnalysisStatus,
    CorrectiveAction,
    FiveWhysAnalysis,
    RootCauseCategory,
    WhyStep,
)
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from pydantic import BaseModel, Field

router = APIRouter(prefix="/five-whys", tags=["五问法"])


# ---- Schemas ----

class WhyStepCreate(BaseModel):
    level: int = Field(ge=1, le=10)
    question: str
    answer: str
    evidence: str | None = None
    is_root_cause: bool = False


class WhyStepUpdate(BaseModel):
    question: str | None = None
    answer: str | None = None
    evidence: str | None = None
    is_root_cause: bool | None = None


class CorrectiveActionCreate(BaseModel):
    title: str
    description: str | None = None
    assignee_id: uuid.UUID | None = None
    due_date: str | None = None
    status: str = "pending"
    priority: str = "medium"
    target_why_level: int | None = None


class CorrectiveActionUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    assignee_id: uuid.UUID | None = None
    due_date: str | None = None
    status: str | None = None
    priority: str | None = None
    completed_at: str | None = None


class AnalysisCreate(BaseModel):
    project_id: uuid.UUID
    title: str
    description: str | None = None
    problem_statement: str
    occurrence_context: str | None = None
    linked_entity_type: str | None = None
    linked_entity_id: uuid.UUID | None = None
    why_steps: list[WhyStepCreate] | None = None


class AnalysisUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    problem_statement: str | None = None
    occurrence_context: str | None = None
    root_cause_category: str | None = None
    root_cause_summary: str | None = None


class AddParticipantRequest(BaseModel):
    user_id: uuid.UUID
    role: str = "participant"


# ---- Helpers ----

async def _load_analysis(db: AsyncSession, analysis_id: uuid.UUID) -> FiveWhysAnalysis:
    """Load analysis with all relationships eagerly using selectinload."""
    result = await db.execute(
        select(FiveWhysAnalysis)
        .where(FiveWhysAnalysis.id == analysis_id)
        .options(
            selectinload(FiveWhysAnalysis.why_chain),
            selectinload(FiveWhysAnalysis.actions),
            selectinload(FiveWhysAnalysis.participants),
        )
    )
    analysis = result.scalar_one_or_none()
    if not analysis:
        raise HTTPException(status_code=404, detail="分析记录不存在")
    return analysis


def _analysis_project_id(analysis: FiveWhysAnalysis) -> uuid.UUID:
    return analysis.project_id

def _why_step_dict(s) -> dict:
    return {
        "id": str(s.id), "level": s.level, "question": s.question,
        "answer": s.answer, "evidence": s.evidence,
        "is_root_cause": s.is_root_cause, "ai_suggested": s.ai_suggested,
    }


def _action_dict(ac) -> dict:
    return {
        "id": str(ac.id), "title": ac.title, "description": ac.description,
        "assignee_id": str(ac.assignee_id) if ac.assignee_id else None,
        "due_date": ac.due_date, "status": ac.status,
        "priority": ac.priority, "target_why_level": ac.target_why_level,
        "completed_at": ac.completed_at,
    }


def _participant_dict(p) -> dict:
    return {
        "id": str(p.id), "user_id": str(p.user_id), "role": p.role,
    }


def _enrich_analysis(a: FiveWhysAnalysis) -> dict:
    return {
        "id": str(a.id),
        "project_id": str(a.project_id),
        "title": a.title,
        "description": a.description,
        "status": a.status,
        "problem_statement": a.problem_statement,
        "occurrence_context": a.occurrence_context,
        "linked_entity_type": a.linked_entity_type,
        "linked_entity_id": str(a.linked_entity_id) if a.linked_entity_id else None,
        "root_cause_category": a.root_cause_category,
        "root_cause_summary": a.root_cause_summary,
        "ai_summary": a.ai_summary,
        "why_chain": [
            _why_step_dict(s) for s in sorted(a.why_chain, key=lambda x: x.level)
        ] if a.why_chain else [],
        "actions": [_action_dict(ac) for ac in a.actions] if a.actions else [],
        "participants": [_participant_dict(p) for p in a.participants] if a.participants else [],
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "updated_at": a.updated_at.isoformat() if a.updated_at else None,
    }


# ---- Analysis CRUD ----

@router.get("/projects/{project_id}/analyses", response_model=list[dict])
async def list_analyses(
    project_id: uuid.UUID,
    status_: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    query = (
        select(FiveWhysAnalysis)
        .where(FiveWhysAnalysis.project_id == project_id)
        .options(
            selectinload(FiveWhysAnalysis.why_chain),
            selectinload(FiveWhysAnalysis.actions),
            selectinload(FiveWhysAnalysis.participants),
        )
    )
    if status_:
        query = query.where(FiveWhysAnalysis.status == status_)
    result = await db.execute(query.order_by(FiveWhysAnalysis.created_at.desc()))
    analyses = result.scalars().all()
    return [_enrich_analysis(a) for a in analyses]


@router.post("/analyses", status_code=status.HTTP_201_CREATED)
async def create_analysis(
    data: AnalysisCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, _user, data.project_id, PermissionResource.projects, PermissionAction.edit
    )
    analysis = FiveWhysAnalysis(
        project_id=data.project_id,
        title=data.title,
        description=data.description,
        problem_statement=data.problem_statement,
        occurrence_context=data.occurrence_context,
        linked_entity_type=data.linked_entity_type,
        linked_entity_id=data.linked_entity_id,
        status=AnalysisStatus.in_progress.value,
    )
    db.add(analysis)
    await db.flush()

    # Create why steps
    if data.why_steps:
        for step_data in data.why_steps:
            step = WhyStep(analysis_id=analysis.id, **step_data.model_dump())
            db.add(step)

    # Add creator as facilitator
    participant = AnalysisParticipant(
        analysis_id=analysis.id, user_id=_user.id, role="facilitator",
    )
    db.add(participant)
    await db.flush()

    # Re-query with eager loading
    analysis = await _load_analysis(db, analysis.id)
    return _enrich_analysis(analysis)


@router.get("/analyses/{analysis_id}")
async def get_analysis(
    analysis_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.view
    )
    return _enrich_analysis(analysis)


@router.put("/analyses/{analysis_id}")
async def update_analysis(
    analysis_id: uuid.UUID,
    data: AnalysisUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(analysis, field, getattr(value, "value", value) if hasattr(value, "value") else value)
    await db.flush()
    # Re-query to get fresh data
    analysis = await _load_analysis(db, analysis_id)
    return _enrich_analysis(analysis)


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_analysis(
    analysis_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.delete
    )
    await db.delete(analysis)
    await db.flush()


# ---- Why Steps ----

@router.post("/analyses/{analysis_id}/whys", status_code=status.HTTP_201_CREATED)
async def add_why_step(
    analysis_id: uuid.UUID,
    data: WhyStepCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    step = WhyStep(analysis_id=analysis_id, **data.model_dump())
    db.add(step)
    await db.flush()
    await db.refresh(step)
    return {
        "id": str(step.id), "level": step.level, "question": step.question,
        "answer": step.answer, "evidence": step.evidence,
        "is_root_cause": step.is_root_cause,
    }


@router.put("/analyses/{analysis_id}/whys/{step_id}")
async def update_why_step(
    analysis_id: uuid.UUID,
    step_id: uuid.UUID,
    data: WhyStepUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(WhyStep).where(WhyStep.id == step_id, WhyStep.analysis_id == analysis_id)
    )
    step = result.scalar_one_or_none()
    if not step:
        raise HTTPException(status_code=404, detail="步骤不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(step, field, value)
    await db.flush()
    return {"id": str(step.id), "level": step.level}


@router.delete("/analyses/{analysis_id}/whys/{step_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_why_step(
    analysis_id: uuid.UUID,
    step_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(WhyStep).where(WhyStep.id == step_id, WhyStep.analysis_id == analysis_id)
    )
    step = result.scalar_one_or_none()
    if not step:
        raise HTTPException(status_code=404, detail="步骤不存在")
    await db.delete(step)
    await db.flush()


# ---- Corrective Actions ----

@router.post("/analyses/{analysis_id}/actions", status_code=status.HTTP_201_CREATED)
async def add_action(
    analysis_id: uuid.UUID,
    data: CorrectiveActionCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    action = CorrectiveAction(analysis_id=analysis_id, **data.model_dump())
    db.add(action)
    await db.flush()
    await db.refresh(action)
    return {"id": str(action.id), "title": action.title, "status": action.status}


@router.put("/analyses/{analysis_id}/actions/{action_id}")
async def update_action(
    analysis_id: uuid.UUID,
    action_id: uuid.UUID,
    data: CorrectiveActionUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(CorrectiveAction).where(
            CorrectiveAction.id == action_id, CorrectiveAction.analysis_id == analysis_id
        )
    )
    action = result.scalar_one_or_none()
    if not action:
        raise HTTPException(status_code=404, detail="纠正措施不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(action, field, value)
    await db.flush()
    return {"id": str(action.id), "title": action.title, "status": action.status}


@router.delete("/analyses/{analysis_id}/actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_action(
    analysis_id: uuid.UUID,
    action_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(CorrectiveAction).where(
            CorrectiveAction.id == action_id, CorrectiveAction.analysis_id == analysis_id
        )
    )
    action = result.scalar_one_or_none()
    if not action:
        raise HTTPException(status_code=404, detail="纠正措施不存在")
    await db.delete(action)
    await db.flush()


# ---- Participants ----

@router.post("/analyses/{analysis_id}/participants", status_code=status.HTTP_201_CREATED)
async def add_participant(
    analysis_id: uuid.UUID,
    data: AddParticipantRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    participant = AnalysisParticipant(analysis_id=analysis_id, **data.model_dump())
    db.add(participant)
    await db.flush()
    return {"id": str(participant.id)}


@router.delete("/analyses/{analysis_id}/participants/{participant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_participant(
    analysis_id: uuid.UUID,
    participant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(AnalysisParticipant).where(
            AnalysisParticipant.id == participant_id,
            AnalysisParticipant.analysis_id == analysis_id,
        )
    )
    p = result.scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="参与者不存在")
    await db.delete(p)
    await db.flush()


# ---- AI-assist for Five Whys ----

@router.post("/analyses/{analysis_id}/ai-suggest")
async def ai_suggest_next_why(
    analysis_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Use AI to suggest the next 'why' question based on current chain."""
    analysis = await _load_analysis(db, analysis_id)
    await ensure_project_permission(
        db, _user, analysis.project_id, PermissionResource.projects, PermissionAction.view
    )
    current_steps = sorted(analysis.why_chain, key=lambda x: x.level)
    last_step = current_steps[-1] if current_steps else None

    if last_step and last_step.level >= 5:
        return {"suggestion": None, "message": "已经到达5层分析，建议标记根因并制定纠正措施"}

    # Try AI service
    try:
        from app.ai.service import get_ai_service
        ai = get_ai_service()
        prompt = f"问题: {analysis.problem_statement}\n"
        for s in current_steps:
            prompt += f"第{s.level}问: 为什么? 回答: {s.answer}\n"
        prompt += f"\n请建议第{len(current_steps)+1}个'为什么'的问题，帮助找到根本原因。只返回问题本身。"

        result = await ai.chat([{"role": "user", "content": prompt}])
        suggestion = result or "为什么会发生这种情况？"
        return {"suggestion": suggestion, "level": len(current_steps) + 1}
    except Exception:
        last_answer = last_step.answer if last_step else analysis.problem_statement
        return {
            "suggestion": f"为什么{last_answer[:50]}？",
            "level": len(current_steps) + 1,
        }


# ---- Project summary ----

@router.get("/projects/{project_id}/summary")
async def get_project_summary(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get Five Whys summary for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(FiveWhysAnalysis)
        .where(FiveWhysAnalysis.project_id == project_id)
        .options(
            selectinload(FiveWhysAnalysis.why_chain),
            selectinload(FiveWhysAnalysis.actions),
        )
    )
    analyses = result.scalars().all()

    total = len(analyses)
    by_status = {}
    by_category = {}
    for a in analyses:
        by_status[a.status] = by_status.get(a.status, 0) + 1
        if a.root_cause_category:
            by_category[a.root_cause_category] = by_category.get(a.root_cause_category, 0) + 1

    return {
        "project_id": str(project_id),
        "total_analyses": total,
        "by_status": by_status,
        "by_root_cause_category": by_category,
        "avg_whys_per_analysis": round(
            sum(len(a.why_chain) for a in analyses) / total, 1
        ) if total > 0 else 0,
        "open_actions": sum(
            sum(1 for ac in a.actions if ac.status != "done") for a in analyses
        ),
    }
