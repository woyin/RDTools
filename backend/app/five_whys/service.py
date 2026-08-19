"""Five Whys (五问法) use-case module.

Encapsulates authorization, workflow rules, persistence, and serialization
so the router only maps HTTP. Per ADR 0004 (use-case deep modules).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.permissions import ensure_project_permission
from app.models.five_whys import (
    AnalysisParticipant,
    AnalysisStatus,
    CorrectiveAction,
    FiveWhysAnalysis,
    WhyStep,
)
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _why_step_dict(s: WhyStep) -> dict:
    return {
        "id": str(s.id), "level": s.level, "question": s.question,
        "answer": s.answer, "evidence": s.evidence,
        "is_root_cause": s.is_root_cause, "ai_suggested": s.ai_suggested,
    }


def _action_dict(ac: CorrectiveAction) -> dict:
    return {
        "id": str(ac.id), "title": ac.title, "description": ac.description,
        "assignee_id": str(ac.assignee_id) if ac.assignee_id else None,
        "due_date": ac.due_date, "status": ac.status,
        "priority": ac.priority, "target_why_level": ac.target_why_level,
        "completed_at": ac.completed_at,
    }


def _participant_dict(p: AnalysisParticipant) -> dict:
    return {
        "id": str(p.id), "user_id": str(p.user_id), "role": p.role,
    }


def enrich_analysis(a: FiveWhysAnalysis) -> dict:
    """Serialize an analysis with its why chain, actions, and participants."""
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


# ---------------------------------------------------------------------------
# Authorization + loading
# ---------------------------------------------------------------------------

async def load_analysis(db: AsyncSession, analysis_id: uuid.UUID) -> FiveWhysAnalysis:
    """Load an analysis with all relationships eagerly loaded."""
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


async def authorize_analysis(
    db: AsyncSession,
    user: User,
    analysis: FiveWhysAnalysis,
    action: PermissionAction,
) -> None:
    """Ensure the user may perform ``action`` on the analysis's project."""
    await ensure_project_permission(
        db, user, analysis.project_id, PermissionResource.projects, action
    )


async def authorize_project(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    action: PermissionAction,
) -> None:
    """Ensure the user may perform ``action`` on the given project."""
    await ensure_project_permission(
        db, user, project_id, PermissionResource.projects, action
    )


async def load_analyses(
    db: AsyncSession,
    project_id: uuid.UUID,
    status: str | None,
) -> list[FiveWhysAnalysis]:
    """List analyses for a project, newest first, with relationships loaded."""
    query = (
        select(FiveWhysAnalysis)
        .where(FiveWhysAnalysis.project_id == project_id)
        .options(
            selectinload(FiveWhysAnalysis.why_chain),
            selectinload(FiveWhysAnalysis.actions),
            selectinload(FiveWhysAnalysis.participants),
        )
    )
    if status:
        query = query.where(FiveWhysAnalysis.status == status)
    result = await db.execute(query.order_by(FiveWhysAnalysis.created_at.desc()))
    return list(result.scalars().all())


# ---------------------------------------------------------------------------
# CRUD use cases
# ---------------------------------------------------------------------------

async def create_analysis(
    db: AsyncSession,
    user: User,
    *,
    project_id: uuid.UUID,
    title: str,
    description: str | None,
    problem_statement: str,
    occurrence_context: str | None,
    linked_entity_type: str | None,
    linked_entity_id: uuid.UUID | None,
    why_steps: Sequence[dict] | None,
) -> dict:
    """Create an analysis with optional why steps and the creator as facilitator."""
    await authorize_project(db, user, project_id, PermissionAction.edit)

    analysis = FiveWhysAnalysis(
        project_id=project_id,
        title=title,
        description=description,
        problem_statement=problem_statement,
        occurrence_context=occurrence_context,
        linked_entity_type=linked_entity_type,
        linked_entity_id=linked_entity_id,
        status=AnalysisStatus.in_progress.value,
    )
    db.add(analysis)
    await db.flush()

    for step_data in why_steps or []:
        db.add(WhyStep(analysis_id=analysis.id, **step_data))

    db.add(AnalysisParticipant(
        analysis_id=analysis.id, user_id=user.id, role="facilitator",
    ))
    await db.flush()

    return enrich_analysis(await load_analysis(db, analysis.id))


async def update_analysis(
    db: AsyncSession,
    user: User,
    analysis_id: uuid.UUID,
    update_data: dict,
) -> dict:
    """Apply a partial update to an analysis and return the enriched result."""
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    for field, value in update_data.items():
        setattr(analysis, field, value)
    await db.flush()
    return enrich_analysis(await load_analysis(db, analysis_id))


async def delete_analysis(
    db: AsyncSession, user: User, analysis_id: uuid.UUID
) -> None:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.delete)
    await db.delete(analysis)
    await db.flush()


async def _load_child(
    db: AsyncSession,
    model,
    entity_id: uuid.UUID,
    analysis_id: uuid.UUID,
    not_found_detail: str,
):
    result = await db.execute(
        select(model).where(model.id == entity_id, model.analysis_id == analysis_id)
    )
    entity = result.scalar_one_or_none()
    if not entity:
        raise HTTPException(status_code=404, detail=not_found_detail)
    return entity


async def add_why_step(
    db: AsyncSession, user: User, analysis_id: uuid.UUID, step_data: dict
) -> dict:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    step = WhyStep(analysis_id=analysis_id, **step_data)
    db.add(step)
    await db.flush()
    await db.refresh(step)
    return {
        "id": str(step.id), "level": step.level, "question": step.question,
        "answer": step.answer, "evidence": step.evidence,
        "is_root_cause": step.is_root_cause,
    }


async def update_why_step(
    db: AsyncSession,
    user: User,
    analysis_id: uuid.UUID,
    step_id: uuid.UUID,
    update_data: dict,
) -> dict:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    step = await _load_child(db, WhyStep, step_id, analysis_id, "步骤不存在")
    for field, value in update_data.items():
        setattr(step, field, value)
    await db.flush()
    return {"id": str(step.id), "level": step.level}


async def delete_why_step(
    db: AsyncSession, user: User, analysis_id: uuid.UUID, step_id: uuid.UUID
) -> None:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    step = await _load_child(db, WhyStep, step_id, analysis_id, "步骤不存在")
    await db.delete(step)
    await db.flush()


async def add_action(
    db: AsyncSession, user: User, analysis_id: uuid.UUID, action_data: dict
) -> dict:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    action = CorrectiveAction(analysis_id=analysis_id, **action_data)
    db.add(action)
    await db.flush()
    await db.refresh(action)
    return {"id": str(action.id), "title": action.title, "status": action.status}


async def update_action(
    db: AsyncSession,
    user: User,
    analysis_id: uuid.UUID,
    action_id: uuid.UUID,
    update_data: dict,
) -> dict:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    action = await _load_child(db, CorrectiveAction, action_id, analysis_id, "纠正措施不存在")
    for field, value in update_data.items():
        setattr(action, field, value)
    await db.flush()
    return {"id": str(action.id), "title": action.title, "status": action.status}


async def delete_action(
    db: AsyncSession, user: User, analysis_id: uuid.UUID, action_id: uuid.UUID
) -> None:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    action = await _load_child(db, CorrectiveAction, action_id, analysis_id, "纠正措施不存在")
    await db.delete(action)
    await db.flush()


async def add_participant(
    db: AsyncSession, user: User, analysis_id: uuid.UUID, participant_data: dict
) -> dict:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    participant = AnalysisParticipant(analysis_id=analysis_id, **participant_data)
    db.add(participant)
    await db.flush()
    return {"id": str(participant.id)}


async def remove_participant(
    db: AsyncSession, user: User, analysis_id: uuid.UUID, participant_id: uuid.UUID
) -> None:
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.edit)
    p = await _load_child(
        db, AnalysisParticipant, participant_id, analysis_id, "参与者不存在"
    )
    await db.delete(p)
    await db.flush()


# ---------------------------------------------------------------------------
# AI assist
# ---------------------------------------------------------------------------

def _build_ai_prompt(analysis: FiveWhysAnalysis) -> str:
    """Compose the chain-of-whys prompt for the AI assist use case."""
    prompt = f"问题: {analysis.problem_statement}\n"
    for s in sorted(analysis.why_chain, key=lambda x: x.level):
        prompt += f"第{s.level}问: 为什么? 回答: {s.answer}\n"
    return prompt


async def suggest_next_why(
    db: AsyncSession, user: User, analysis_id: uuid.UUID
) -> dict:
    """Suggest the next 'why' question based on the current chain."""
    analysis = await load_analysis(db, analysis_id)
    await authorize_analysis(db, user, analysis, PermissionAction.view)

    current_steps = sorted(analysis.why_chain, key=lambda x: x.level)
    last_step = current_steps[-1] if current_steps else None
    next_level = len(current_steps) + 1

    if last_step and last_step.level >= 5:
        return {"suggestion": None, "message": "已经到达5层分析，建议标记根因并制定纠正措施"}

    try:
        from app.ai.service import get_ai_service
        ai = get_ai_service()
        prompt = _build_ai_prompt(analysis)
        prompt += f"\n请建议第{next_level}个'为什么'的问题，帮助找到根本原因。只返回问题本身。"
        result = await ai.chat([{"role": "user", "content": prompt}])
        suggestion = result or "为什么会发生这种情况？"
    except Exception:
        last_answer = last_step.answer if last_step else analysis.problem_statement
        suggestion = f"为什么{last_answer[:50]}？"
    return {"suggestion": suggestion, "level": next_level}


# ---------------------------------------------------------------------------
# Project summary
# ---------------------------------------------------------------------------

async def project_summary(
    db: AsyncSession, user: User, project_id: uuid.UUID
) -> dict:
    """Aggregate Five Whys stats for a project."""
    await authorize_project(db, user, project_id, PermissionAction.view)
    result = await db.execute(
        select(FiveWhysAnalysis)
        .where(FiveWhysAnalysis.project_id == project_id)
        .options(
            selectinload(FiveWhysAnalysis.why_chain),
            selectinload(FiveWhysAnalysis.actions),
        )
    )
    analyses = list(result.scalars().all())

    total = len(analyses)
    by_status: dict[str, int] = {}
    by_category: dict[str, int] = {}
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
