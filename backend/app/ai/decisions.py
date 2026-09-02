"""AI decision ledger — append-only record of human decisions on AI outputs.

Retro/prompt-optimization data source: adoption rate and decision latency
per AI output type. Write paths share the caller's transaction so the
ledger can never diverge from the business change it certifies.
"""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_decision import AIDecisionEvent, AIDecisionType


async def record_decision(
    db: AsyncSession,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    decision: str,
    user_id: uuid.UUID | None = None,
    note: str | None = None,
) -> AIDecisionEvent:
    """Append one decision; flushes so the caller's commit makes it atomic."""
    if decision not in {item.value for item in AIDecisionType}:
        raise ValueError(f"未知的 AI 决策类型: {decision}")
    event = AIDecisionEvent(
        subject_type=subject_type,
        subject_id=subject_id,
        decision=decision,
        user_id=user_id,
        note=note,
    )
    db.add(event)
    await db.flush()
    return event


async def list_decisions(
    db: AsyncSession,
    *,
    subject_type: str | None = None,
    subject_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[AIDecisionEvent]:
    stmt = (
        select(AIDecisionEvent)
        .order_by(AIDecisionEvent.decided_at.desc())
        .limit(limit)
    )
    if subject_type is not None:
        stmt = stmt.where(AIDecisionEvent.subject_type == subject_type)
    if subject_id is not None:
        stmt = stmt.where(AIDecisionEvent.subject_id == subject_id)
    return list((await db.execute(stmt)).scalars().all())


async def decision_summary(
    db: AsyncSession,
    *,
    subject_type: str | None = None,
) -> dict:
    """Adoption metrics per decision value, e.g. {"accepted": 7, "rejected": 2}."""
    stmt = select(
        AIDecisionEvent.decision, func.count(AIDecisionEvent.id)
    ).group_by(AIDecisionEvent.decision)
    if subject_type is not None:
        stmt = stmt.where(AIDecisionEvent.subject_type == subject_type)
    return {decision: count for decision, count in (await db.execute(stmt)).all()}
