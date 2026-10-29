"""Persistent scheduler for daily project maintenance jobs.

The scheduler only writes durable job intents. A PostgreSQL transaction-level
advisory lock elects one scheduler for each tick; unique intent keys remain the
final deduplication guard if a tick is retried or run on SQLite.
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger
from app.models.execution_job import ExecutionJob, ExecutionJobAction
from app.models.project import Project

logger = get_logger("app.execution.scheduler")

SCHEDULED_KINDS = {"daily_snapshot", "ai_health", "workspace_sweep", "ai_automation"}
SCHEDULER_LOCK_ID = 6_248_119_287_300_928
SCHEDULER_POLL_SECONDS = 60
WORKSPACE_SWEEP_INTERVAL_MINUTES = 15
DEFAULT_CATCH_UP_DAYS = 3


def daily_idempotency_key(
    kind: str,
    day: date | None = None,
    project_id: uuid.UUID | None = None,
) -> str:
    """Return one stable daily intent key, optionally scoped to a project."""
    day = day or datetime.now(UTC).date()
    scope = f"{project_id}:" if project_id is not None else ""
    return f"{scope}{kind}:{day.isoformat()}"


def _sweep_window_start(now: datetime) -> datetime:
    """Floor a timestamp to the start of its 15-minute UTC bucket."""
    current = now.astimezone(UTC)
    minute = current.minute - current.minute % WORKSPACE_SWEEP_INTERVAL_MINUTES
    return current.replace(minute=minute, second=0, microsecond=0)


def scheduled_task_idempotency_key(
    project_id: uuid.UUID,
    kind: str,
    *,
    day: date | None = None,
    window_start: datetime | None = None,
) -> str:
    if kind == "ai_automation":
        raise ValueError("AI automation jobs use rule-and-source idempotency keys")
    if kind not in SCHEDULED_KINDS:
        raise ValueError(f"unsupported scheduled task: {kind}")
    if kind == "workspace_sweep":
        start = _sweep_window_start(window_start or datetime.now(UTC))
        return f"{project_id}:{kind}:{start:%Y%m%dT%H%MZ}"
    return daily_idempotency_key(kind, day=day, project_id=project_id)


def _scheduled_task_window(project_id: uuid.UUID, payload: Any) -> tuple[str, datetime]:
    """Validate the payload envelope and return its kind and UTC window."""
    if not isinstance(payload, dict):
        raise ValueError("scheduled task payload must be an object")
    kind = payload.get("kind")
    if kind not in SCHEDULED_KINDS or payload.get("project_id") != str(project_id):
        raise ValueError("scheduled task kind or project scope is invalid")
    raw_scheduled_for = payload.get("scheduled_for")
    if not isinstance(raw_scheduled_for, str):
        raise ValueError("scheduled task window is missing")
    try:
        scheduled_for = datetime.fromisoformat(raw_scheduled_for)
    except ValueError as exc:
        raise ValueError("scheduled task window is invalid") from exc
    if scheduled_for.tzinfo is None:
        raise ValueError("scheduled task window must include a timezone")
    return kind, scheduled_for.astimezone(UTC)


def _validate_automation_source_key(payload: dict, idempotency_key: str | None) -> None:
    """Require an automation payload whose source matches its idempotency key."""
    dedupe_key = payload.get("dedupe_key")
    if not isinstance(dedupe_key, str) or not dedupe_key:
        raise ValueError("AI automation source key is missing")
    from app.automations.ai_drafts import automation_idempotency_key

    if idempotency_key != automation_idempotency_key(dedupe_key):
        raise ValueError("AI automation source does not match its idempotency key")


def _expected_window_key(project_id: uuid.UUID, kind: str, scheduled_for: datetime) -> str:
    """Return the idempotency key implied by an aligned task window."""
    if kind == "workspace_sweep":
        if _sweep_window_start(scheduled_for) != scheduled_for:
            raise ValueError("workspace sweep window is not aligned")
        return scheduled_task_idempotency_key(project_id, kind, window_start=scheduled_for)
    if any((scheduled_for.hour, scheduled_for.minute, scheduled_for.second,
            scheduled_for.microsecond)):
        raise ValueError("daily task window is not aligned")
    return scheduled_task_idempotency_key(project_id, kind, day=scheduled_for.date())


def validate_scheduled_task_payload(
    *,
    project_id: uuid.UUID,
    payload: Any,
    idempotency_key: str | None,
) -> tuple[str, datetime]:
    """Validate a persisted task's project and window before dispatch/replay."""
    kind, scheduled_for = _scheduled_task_window(project_id, payload)
    if kind == "ai_automation":
        _validate_automation_source_key(payload, idempotency_key)
        return kind, scheduled_for
    if idempotency_key != _expected_window_key(project_id, kind, scheduled_for):
        raise ValueError("scheduled task window does not match its idempotency key")
    return kind, scheduled_for


async def enqueue_scheduled_job(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    kind: str,
    payload: dict[str, Any] | None = None,
    day: date | None = None,
    window_start: datetime | None = None,
) -> tuple[bool, str]:
    """Persist one project-scoped task; duplicate windows do not abort a batch."""
    key = scheduled_task_idempotency_key(
        project_id, kind, day=day, window_start=window_start
    )
    when = window_start or datetime.combine(
        day or datetime.now(UTC).date(), datetime.min.time(), tzinfo=UTC
    )
    task_payload = dict(payload or {})
    task_payload.update(
        kind=kind,
        project_id=str(project_id),
        scheduled_for=when.astimezone(UTC).isoformat(),
    )
    job = ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.scheduled_task.value,
        idempotency_key=key,
        payload=task_payload,
        lineage_status="system",
    )
    try:
        # Isolate a conflicting unique-key insert with a savepoint. A duplicate
        # must not roll back other project/kind intents in the same scheduler tick.
        async with db.begin_nested():
            db.add(job)
            await db.flush()
    except IntegrityError:
        return False, key
    logger.info("scheduled task enqueued: %s", key)
    return True, key


async def enqueue_daily_jobs(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    kinds: tuple[str, ...] = ("daily_snapshot", "ai_health"),
    day: date | None = None,
) -> dict[str, bool]:
    """Enqueue the daily project tasks for a given UTC date."""
    results: dict[str, bool] = {}
    for kind in kinds:
        created, _ = await enqueue_scheduled_job(
            db, project_id=project_id, kind=kind, payload={}, day=day
        )
        results[kind] = created
    return results


async def catch_up_missed_days(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    kinds: tuple[str, ...] = ("daily_snapshot", "ai_health"),
    window_days: int = DEFAULT_CATCH_UP_DAYS,
    today: date | None = None,
) -> dict[str, list[date]]:
    """Fill at most ``window_days`` missed dates; never replay older history."""
    if window_days < 0:
        raise ValueError("window_days must be nonnegative")
    current_day = today or datetime.now(UTC).date()
    results: dict[str, list[date]] = {}
    for kind in kinds:
        filled: list[date] = []
        for offset in range(window_days, 0, -1):
            day = current_day - timedelta(days=offset)
            created, _ = await enqueue_scheduled_job(
                db,
                project_id=project_id,
                kind=kind,
                payload={"catch_up": True},
                day=day,
            )
            if created:
                filled.append(day)
        results[kind] = filled
    return results


async def _try_scheduler_tick_lock(db: AsyncSession) -> bool:
    """Coordinate schedulers on PostgreSQL; unique job keys guard other DBs."""
    bind = db.get_bind()
    if bind is None or getattr(bind.dialect, "name", "") != "postgresql":
        return True
    return bool(
        await db.scalar(
            text("SELECT pg_try_advisory_xact_lock(:lock_id)"),
            {"lock_id": SCHEDULER_LOCK_ID},
        )
    )


async def run_scheduler_once(
    session_factory,
    *,
    now: datetime | None = None,
    catch_up_days: int = DEFAULT_CATCH_UP_DAYS,
) -> int:
    """Write the current bounded schedule window and return new intents."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    today = current.date()
    sweep_start = _sweep_window_start(current)
    created_count = 0
    async with session_factory() as db:
        if not await _try_scheduler_tick_lock(db):
            await db.rollback()
            return 0
        project_ids = list(
            (await db.execute(
                select(Project.id).where(Project.status == "active").order_by(Project.id)
            )).scalars().all()
        )
        for project_id in project_ids:
            prior_days = await catch_up_missed_days(
                db,
                project_id=project_id,
                window_days=catch_up_days,
                today=today,
            )
            created_count += sum(len(days) for days in prior_days.values())
            daily = await enqueue_daily_jobs(db, project_id=project_id, day=today)
            created_count += sum(daily.values())
            sweep_created, _ = await enqueue_scheduled_job(
                db,
                project_id=project_id,
                kind="workspace_sweep",
                window_start=sweep_start,
            )
            created_count += int(sweep_created)

            # Weekly AI automations write durable intents only. The worker
            # rechecks rule state, project permission, feature switch and
            # budget immediately before a provider call.
            if current.weekday() == 0 and current.hour >= 9:
                from app.automations.ai_drafts import enqueue_ai_automation
                from app.models.automation import AutomationAction, AutomationRule

                prior_monday = today - timedelta(days=7)
                prior_sunday = prior_monday + timedelta(days=6)
                weekly_rules = list((await db.scalars(
                    select(AutomationRule).where(
                        AutomationRule.project_id == project_id,
                        AutomationRule.trigger == "weekly_schedule",
                        AutomationRule.action == AutomationAction.generate_ai_draft.value,
                        AutomationRule.is_active.is_(True),
                    ).order_by(AutomationRule.id)
                )).all())
                for rule in weekly_rules:
                    created = await enqueue_ai_automation(
                        db,
                        rule=rule,
                        trigger="weekly_schedule",
                        source_ref=f"weekly_report:{prior_monday.isoformat()}:{prior_sunday.isoformat()}",
                        source_revision=None,
                        dedupe_key=f"{rule.id}:{rule.version}:weekly:{prior_monday.isoformat()}",
                        scheduled_for=current,
                        extra_payload={
                            "week_start": prior_monday.isoformat(),
                            "week_end": prior_sunday.isoformat(),
                        },
                    )
                    created_count += int(created)
        await db.commit()
    return created_count


async def scheduler_loop(
    session_factory,
    *,
    stop_event: asyncio.Event,
    poll_seconds: float = SCHEDULER_POLL_SECONDS,
    catch_up_days: int = DEFAULT_CATCH_UP_DAYS,
) -> None:
    """Continuously persist due schedule intents until the process drains."""
    if poll_seconds <= 0:
        raise ValueError("poll_seconds must be positive")
    logger.info("persistent scheduler started")
    while not stop_event.is_set():
        try:
            await run_scheduler_once(session_factory, catch_up_days=catch_up_days)
            delay = poll_seconds
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("persistent scheduler tick failed")
            delay = min(poll_seconds, 5.0)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except TimeoutError:
            continue


def main() -> None:
    """Entry point: ``python -m app.execution.scheduler``."""
    from app.core.database import async_session, engine

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--poll-seconds", type=float, default=SCHEDULER_POLL_SECONDS)
    parser.add_argument("--catch-up-days", type=int, default=DEFAULT_CATCH_UP_DAYS)
    args = parser.parse_args()
    if args.poll_seconds <= 0 or args.catch_up_days < 0:
        parser.error("poll/catch-up limits must be nonnegative; poll must be positive")

    async def serve() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        try:
            await scheduler_loop(
                async_session,
                stop_event=stop,
                poll_seconds=args.poll_seconds,
                catch_up_days=args.catch_up_days,
            )
        finally:
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.remove_signal_handler(sig)
            await engine.dispose()

    asyncio.run(serve())


if __name__ == "__main__":
    main()
