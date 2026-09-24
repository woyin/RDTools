"""AI Usage persistence service (T10)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.pricing import calculate_cost_usd
from app.models.ai_usage import AIUsageRecord


async def record_ai_usage(
    db: AsyncSession,
    *,
    call_id: str,
    project_id: uuid.UUID,
    task_type: str,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
    latency_ms: int | None = None,
    user_id: uuid.UUID | None = None,
    subject_id: str | None = None,
    run_id: uuid.UUID | None = None,
    draft_id: uuid.UUID | None = None,
    prompt_version: str | None = None,
    pricing_version: str = "2026-q1",
) -> tuple[bool, AIUsageRecord]:
    """Persist an attributable AI usage and cost record idempotently.

    Returns (is_duplicate, record). If the call_id was already recorded,
    it returns the existing record without double-counting.
    """
    stmt = select(AIUsageRecord).where(AIUsageRecord.call_id == call_id)
    existing = (await db.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        return True, existing

    total_tokens = prompt_tokens + completion_tokens
    cost = calculate_cost_usd(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        pricing_version=pricing_version,
    )

    measurement_status = "measured" if cost is not None else "tokens_only"

    record = AIUsageRecord(
        call_id=call_id,
        project_id=project_id,
        user_id=user_id,
        task_type=task_type,
        subject_id=subject_id,
        run_id=run_id,
        draft_id=draft_id,
        provider=provider,
        model=model,
        prompt_version=prompt_version,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        total_tokens=total_tokens,
        latency_ms=latency_ms,
        pricing_version=pricing_version,
        cost_usd=cost,
        measurement_status=measurement_status,
    )
    db.add(record)
    await db.flush()
    await db.refresh(record)
    return False, record
