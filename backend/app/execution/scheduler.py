"""Coordinated persistent background scheduling (R18).

Two (or more) scheduler processes must not generate the same daily task
twice. Coordination is via execution_jobs with a deterministic daily
idempotency key (``{kind}:{date}``): whoever inserts first wins, the loser's
insert violates the unique intent constraint and is ignored. Cleanup only
touches workspaces NOT referenced by live runs / pending approvals / release
receipts (reusing the existing sweeper rule).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger
from app.models.execution_job import ExecutionJob, ExecutionJobAction

logger = get_logger("app.execution.scheduler")

SCHEDULED_KINDS = {
    "daily_snapshot": ExecutionJobAction.agent_run,  # placeholder action mapping
    "ai_health": ExecutionJobAction.agent_run,
    "workspace_sweep": ExecutionJobAction.agent_run,
}


def daily_idempotency_key(kind: str, day: date | None = None) -> str:
    """Deterministic key: one job per kind per day."""
    day = day or datetime.now(timezone.utc).date()
    return f"{kind}:{day.isoformat()}"


async def enqueue_scheduled_job(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    kind: str,
    payload: dict[str, Any],
    day: date | None = None,
) -> tuple[bool, str]:
    """Enqueue one scheduled job with day-window dedup.

    Returns (created, key). A duplicate insert (another scheduler process
    won) is not an error: the job already exists for this window.
    """
    key = daily_idempotency_key(kind, day)
    job = ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.agent_run.value,
        idempotency_key=key,
        payload=payload,
    )
    db.add(job)
    try:
        await db.flush()
        logger.info("scheduled job enqueued: %s", key)
        return True, key
    except IntegrityError:
        await db.rollback()
        return False, key


async def enqueue_daily_jobs(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    kinds: tuple[str, ...] = ("daily_snapshot", "ai_health", "workspace_sweep"),
    day: date | None = None,
) -> dict[str, bool]:
    """Enqueue every requested daily kind; duplicates report False."""
    results: dict[str, bool] = {}
    for kind in kinds:
        created, _ = await enqueue_scheduled_job(
            db, project_id=project_id, kind=kind, payload={"kind": kind}, day=day
        )
        results[kind] = created
    return results


async def catch_up_missed_days(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    kinds: tuple[str, ...] = ("daily_snapshot", "ai_health", "workspace_sweep"),
    window_days: int = 3,
) -> dict[str, list[date]]:
    """Re-enqueue missed daily windows within an explicit bounded window.

    Never replays unbounded history: at most ``window_days`` back from today.
    """
    results: dict[str, list[date]] = {}
    today = datetime.now(timezone.utc).date()
    for kind in kinds:
        filled: list[date] = []
        for offset in range(window_days, 0, -1):
            day = today - timedelta(days=offset)
            created, _ = await enqueue_scheduled_job(
                db, project_id=project_id, kind=kind,
                payload={"kind": kind, "catch_up": True}, day=day,
            )
            if created:
                filled.append(day)
        results[kind] = filled
    return results
