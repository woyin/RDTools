"""Project AI budget checks with transactional reservations for in-flight calls."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.features import ensure_ai_feature_enabled
from app.ai.pricing import calculate_cost_usd
from app.ai.providers.base import AIUsageContext, AIUsageObservation
from app.core.database import async_session
from app.models.ai_budget_reservation import AIBudgetReservation
from app.models.ai_usage import AIUsageRecord
from app.models.project import Project



def _month_start(now: datetime) -> date:
    return date(now.year, now.month, 1)


def _prompt_tokens(messages: list[dict[str, str]]) -> int:
    chars = sum(len(message.get("content", "")) for message in messages)
    # Conservative approximation with a 20% safety margin for mixed scripts.
    return math.ceil(chars / 3 * 1.2)


async def _usage_totals(db: AsyncSession, project_id: uuid.UUID, period: date) -> tuple[int, Decimal | None, bool]:
    legacy = await db.execute(
        select(
            func.coalesce(func.sum(AIUsageRecord.total_tokens), 0),
            func.sum(AIUsageRecord.cost_usd),
            func.count(AIUsageRecord.id),
            func.count(AIUsageRecord.cost_usd),
        ).where(
            AIUsageRecord.project_id == project_id,
            AIUsageRecord.created_at >= datetime.combine(period, datetime.min.time(), tzinfo=UTC),
            AIUsageRecord.budget_reservation_id.is_(None),
        )
    )
    tokens, cost, count, priced_count = legacy.one()
    settled = await db.execute(
        select(
            func.coalesce(func.sum(AIBudgetReservation.settled_tokens), 0),
            func.sum(AIBudgetReservation.settled_cost_usd),
            func.count(AIBudgetReservation.id),
            func.count(AIBudgetReservation.settled_cost_usd),
        ).where(
            AIBudgetReservation.project_id == project_id,
            AIBudgetReservation.period_start == period,
            AIBudgetReservation.status == "settled",
        )
    )
    settled_tokens, settled_cost, settled_count, settled_priced = settled.one()
    active = await db.execute(
        select(
            func.coalesce(func.sum(AIBudgetReservation.reserved_tokens), 0),
            func.sum(AIBudgetReservation.reserved_cost_usd),
            func.count(AIBudgetReservation.id),
            func.count(AIBudgetReservation.reserved_cost_usd),
        ).where(
            AIBudgetReservation.project_id == project_id,
            AIBudgetReservation.period_start == period,
            AIBudgetReservation.status == "reserved",
            AIBudgetReservation.expires_at > datetime.now(UTC),
        )
    )
    active_tokens, active_cost, active_count, active_priced = active.one()
    all_count = int(count or 0) + int(settled_count or 0) + int(active_count or 0)
    all_priced = int(priced_count or 0) + int(settled_priced or 0) + int(active_priced or 0)
    summed_cost = None if all_count != all_priced else (
        Decimal(cost or 0) + Decimal(settled_cost or 0) + Decimal(active_cost or 0)
    )
    return int(tokens or 0) + int(settled_tokens or 0) + int(active_tokens or 0), summed_cost, all_count != all_priced


def _estimate_cost(model: str, prompt_tokens: int, max_output: Any) -> Decimal | None:
    """Estimate the reservation cost for the maximum expected usage."""
    return calculate_cost_usd(
        model, prompt_tokens, max(1, int(max_output)), cached_tokens=0,
    )


def _require_known_pricing_for_usd_only(
    *,
    token_limit: Any,
    usd_limit: Any,
    unknown_cost: bool,
    usage_cost: Decimal | None,
    estimated_cost: Decimal | None,
) -> None:
    """A USD-only budget cannot treat unknown pricing or history as free."""
    if usd_limit is None or token_limit is not None:
        return
    # Projects can always set a token ceiling instead of an unpriced USD one.
    if unknown_cost or usage_cost is None or estimated_cost is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "ai_budget_requires_known_pricing", "message": "当前价格或历史费用未知，请设置月度 token 上限"},
        )


def _check_token_budget(
    token_limit: Any, usage_tokens: int, reserve_tokens: int
) -> None:
    """Reject the call when the monthly token ceiling would be exceeded."""
    if token_limit is not None and usage_tokens + reserve_tokens > int(token_limit):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "ai_budget_exceeded", "budget": "tokens", "limit": int(token_limit), "used": usage_tokens},
        )


def _check_usd_budget(
    usd_limit: Any,
    *,
    unknown_cost: bool,
    usage_cost: Decimal | None,
    estimated_cost: Decimal | None,
) -> None:
    """Reject the call when the monthly USD ceiling would be exceeded."""
    if usd_limit is None:
        return
    if unknown_cost or usage_cost is None or estimated_cost is None:
        # Unknown pricing already failed closed above unless a token ceiling
        # is set; that ceiling stays the explicit guard for such projects.
        return
    if usage_cost + estimated_cost > Decimal(str(usd_limit)):
        raise HTTPException(
            status_code=429,
            detail={"code": "ai_budget_exceeded", "budget": "usd", "limit": str(usd_limit), "used": str(usage_cost)},
        )


def _reservation_row(
    *,
    project: Project,
    feature_id: str | None,
    period: date,
    reserve_tokens: int,
    estimated_cost: Decimal | None,
    now: datetime,
) -> AIBudgetReservation:
    """Build the in-flight reservation row with its 10-minute expiry."""
    return AIBudgetReservation(
        project_id=project.id,
        feature_id=feature_id,
        period_start=period,
        reserved_tokens=reserve_tokens,
        reserved_cost_usd=estimated_cost,
        status="reserved",
        expires_at=now + timedelta(minutes=10),
    )


async def reserve_ai_budget(
    context: AIUsageContext,
    messages: list[dict[str, str]],
    kwargs: dict,
) -> uuid.UUID | None:
    """Reserve the maximum expected usage before a registered project call."""
    if context.project_id is None or context.feature_id is None:
        return None
    now = datetime.now(UTC)
    period = _month_start(now)
    max_output = kwargs.get("max_tokens", 4096)
    estimated_prompt = _prompt_tokens(messages)
    reserve_tokens = estimated_prompt + max(1, int(max_output))
    async with async_session() as db:
        # PostgreSQL serializes competing requests on this project row. SQLite
        # serializes the writes; both re-check usage after acquiring the lock.
        project = await db.scalar(
            select(Project).where(Project.id == context.project_id).with_for_update()
        )
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        if context.feature_id:
            await ensure_ai_feature_enabled(db, context.project_id, context.feature_id)
        settings = project.ai_settings or {}
        token_limit = settings.get("monthly_token_budget")
        usd_limit = settings.get("monthly_budget_usd")
        if token_limit is None and usd_limit is None:
            return None
        usage_tokens, usage_cost, unknown_cost = await _usage_totals(db, project.id, period)
        model = context.model_name or ""
        estimated_cost = _estimate_cost(model, estimated_prompt, max_output)
        _require_known_pricing_for_usd_only(
            token_limit=token_limit,
            usd_limit=usd_limit,
            unknown_cost=unknown_cost,
            usage_cost=usage_cost,
            estimated_cost=estimated_cost,
        )
        _check_token_budget(token_limit, usage_tokens, reserve_tokens)
        _check_usd_budget(
            usd_limit,
            unknown_cost=unknown_cost,
            usage_cost=usage_cost,
            estimated_cost=estimated_cost,
        )
        reservation = _reservation_row(
            project=project,
            feature_id=context.feature_id,
            period=period,
            reserve_tokens=reserve_tokens,
            estimated_cost=estimated_cost,
            now=now,
        )
        db.add(reservation)
        await db.commit()
        return reservation.id


async def settle_ai_budget(
    db: AsyncSession,
    reservation_id: uuid.UUID | None,
    observation: AIUsageObservation,
    record: AIUsageRecord,
) -> None:
    if reservation_id is None:
        return
    reservation = await db.scalar(
        select(AIBudgetReservation).where(AIBudgetReservation.id == reservation_id).with_for_update()
    )
    if reservation is None or reservation.status != "reserved":
        return
    has_measurement = record.total_tokens is not None or record.cost_usd is not None
    if observation.status == "error" and not has_measurement:
        reservation.status = "released"
    else:
        reservation.status = "settled"
        reservation.settled_tokens = (
            record.total_tokens if record.total_tokens is not None else reservation.reserved_tokens
        )
        reservation.settled_cost_usd = record.cost_usd


async def release_ai_budget(reservation_id: uuid.UUID) -> None:
    """Release failed/cancelled reservations; settled ones remain accounted."""
    async with async_session() as db:
        await db.execute(
            update(AIBudgetReservation)
            .where(AIBudgetReservation.id == reservation_id, AIBudgetReservation.status == "reserved")
            .values(status="released")
        )
        await db.commit()


async def settle_unreported_ai_budget(reservation_id: uuid.UUID) -> None:
    """Charge the reservation ceiling if a successful call reported no usage."""
    async with async_session() as db:
        reservation = await db.scalar(
            select(AIBudgetReservation)
            .where(AIBudgetReservation.id == reservation_id)
            .with_for_update()
        )
        if reservation is not None and reservation.status == "reserved":
            reservation.status = "settled"
            reservation.settled_tokens = reservation.reserved_tokens
            reservation.settled_cost_usd = None
            await db.commit()
        else:
            await db.rollback()


async def project_ai_usage(db: AsyncSession, project_id: uuid.UUID, *, since: datetime) -> dict:
    rows = (await db.execute(
        select(AIUsageRecord).where(
            AIUsageRecord.project_id == project_id,
            AIUsageRecord.created_at >= since,
        )
    )).scalars().all()
    grouped: dict[str, list[AIUsageRecord]] = {}
    for row in rows:
        grouped.setdefault(row.feature_id or row.task_type, []).append(row)
    feature_rows = []
    for feature_id, records in sorted(grouped.items()):
        latencies = sorted(row.latency_ms for row in records if row.latency_ms is not None)
        def percentile(p: float) -> int | None:
            if not latencies:
                return None
            return latencies[max(0, math.ceil(p * len(latencies)) - 1)]
        known_costs = [row.cost_usd for row in records]
        feature_rows.append({
            "feature_id": feature_id,
            "calls": len(records),
            "cost_usd": str(sum((cost for cost in known_costs if cost is not None), Decimal(0))) if all(cost is not None for cost in known_costs) else None,
            "latency_p50_ms": percentile(0.5),
            "latency_p95_ms": percentile(0.95),
        })
    return {"features": feature_rows, "calls": len(rows)}


async def project_ai_budget_snapshot(db: AsyncSession, project: Project) -> dict:
    now = datetime.now(UTC)
    period = _month_start(now)
    tokens, cost, unknown_cost = await _usage_totals(db, project.id, period)
    settings = project.ai_settings or {}
    token_limit = settings.get("monthly_token_budget")
    usd_limit = settings.get("monthly_budget_usd")
    token_ratio = tokens / token_limit if token_limit else None
    cost_ratio = float(cost / Decimal(str(usd_limit))) if cost is not None and usd_limit else None
    ratio = max((value for value in (token_ratio, cost_ratio) if value is not None), default=0.0)
    return {
        "period_start": period.isoformat(),
        "monthly_token_budget": token_limit,
        "monthly_budget_usd": str(usd_limit) if usd_limit is not None else None,
        "used_tokens": tokens,
        "used_cost_usd": str(cost) if cost is not None and not unknown_cost else None,
        "cost_unknown": unknown_cost,
        "warning_level": "exceeded" if ratio >= 1 else "warning" if ratio >= 0.8 else "ok",
        "usage_percent": min(100.0, round(ratio * 100, 1)),
    }
