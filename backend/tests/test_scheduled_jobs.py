"""Coordinated persistent scheduling tests (R18)."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.scheduler import (
    daily_idempotency_key,
    enqueue_daily_jobs,
    enqueue_scheduled_job,
)
from app.models.execution_job import ExecutionJob
from app.models.project import Project
from app.models.user import User


async def _project(db: AsyncSession) -> uuid.UUID:
    owner = User(
        username=f"sch-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"SCH-{uuid.uuid4().hex[:6]}",
        key=f"SC{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    return project.id


def test_daily_key_is_deterministic_per_day():
    from datetime import date

    day = date(2026, 9, 13)
    k1 = daily_idempotency_key("daily_snapshot", day)
    k2 = daily_idempotency_key("daily_snapshot", day)
    assert k1 == k2
    assert k1 != daily_idempotency_key("ai_health", day)
    assert k1 != daily_idempotency_key("daily_snapshot", date(2026, 9, 12))


@pytest.mark.asyncio
async def test_two_schedulers_do_not_duplicate_same_day(db_session):
    """两个调度进程竞争同日任务：仅一方插入成功。"""
    project_id = await _project(db_session)

    # Two scheduler processes = two transactions; commit between them.
    first_created, key = await enqueue_scheduled_job(
        db_session, project_id=project_id, kind="daily_snapshot", payload={}
    )
    await db_session.commit()
    second_created, key2 = await enqueue_scheduled_job(
        db_session, project_id=project_id, kind="daily_snapshot", payload={}
    )
    await db_session.rollback()  # loser's tx is discarded

    assert first_created is True
    assert second_created is False  # deduped
    assert key == key2

    jobs = (
        await db_session.execute(
            select(ExecutionJob).where(
                ExecutionJob.idempotency_key == key
            )
        )
    ).scalars().all()
    assert len(jobs) == 1


@pytest.mark.asyncio
async def test_enqueue_daily_jobs_reports_each_kind(db_session):
    project_id = await _project(db_session)
    results = await enqueue_daily_jobs(
        db_session, project_id=project_id,
        kinds=("daily_snapshot", "ai_health"),
    )
    await db_session.commit()
    assert results == {"daily_snapshot": True, "ai_health": True}

    # Re-running the same window: all deduped.
    results2 = await enqueue_daily_jobs(
        db_session, project_id=project_id,
        kinds=("daily_snapshot", "ai_health"),
    )
    assert results2 == {"daily_snapshot": False, "ai_health": False}


@pytest.mark.asyncio
async def test_catch_up_fills_missed_window_with_bound(db_session):
    project_id = await _project(db_session)
    from app.execution.scheduler import catch_up_missed_days

    results = await catch_up_missed_days(
        db_session, project_id=project_id, window_days=3
    )
    await db_session.commit()
    # All 3 kinds each filled up to 3 missed days (no prior enqueues).
    assert all(len(days) == 3 for days in results.values())

    # Running catch-up again: nothing new (bounded window, no unbounded replay).
    results2 = await catch_up_missed_days(
        db_session, project_id=project_id, window_days=3
    )
    assert all(len(days) == 0 for days in results2.values())
