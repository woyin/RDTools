"""Real PostgreSQL coordination for persistent scheduled work."""

import asyncio
from datetime import UTC, datetime
import uuid

import pytest
from sqlalchemy import select

from app.execution.scheduler import run_scheduler_once
from app.models.execution_job import ExecutionJob, ExecutionJobAction
from app.models.project import Project
from app.models.user import User


@pytest.mark.asyncio
async def test_concurrent_scheduler_processes_enqueue_each_window_once(
    pg_session, pg_session_factory
):
    owner = User(
        username=f"sched-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(
        name="Scheduled project",
        key=f"S{uuid.uuid4().hex[:7].upper()}",
        owner_id=owner.id,
        status="active",
    )
    pg_session.add(project)
    await pg_session.commit()

    now = datetime(2026, 9, 28, 10, 7, tzinfo=UTC)
    first, second = await asyncio.gather(
        run_scheduler_once(pg_session_factory, now=now),
        run_scheduler_once(pg_session_factory, now=now),
    )

    jobs = (
        await pg_session.execute(
            select(ExecutionJob).where(ExecutionJob.project_id == project.id)
        )
    ).scalars().all()
    assert first + second == 9  # three bounded days, today, and one sweep window
    assert len(jobs) == 9
    assert all(job.action == ExecutionJobAction.scheduled_task.value for job in jobs)
    assert len({(job.action, job.idempotency_key) for job in jobs}) == len(jobs)
