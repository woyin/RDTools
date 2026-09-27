"""Coordinated persistent scheduling tests (R18)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.scheduler import (
    daily_idempotency_key,
    enqueue_daily_jobs,
    enqueue_scheduled_job,
    run_scheduler_once,
)
from app.models.execution_job import (
    ExecutionAttempt,
    ExecutionJob,
    ExecutionJobAction,
    ExecutionJobStatus,
)
from app.models.project import Project
from app.models.sprint import Sprint
from app.models.sprint_snapshot import SprintSnapshot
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
    day = date(2026, 9, 13)
    k1 = daily_idempotency_key("daily_snapshot", day)
    k2 = daily_idempotency_key("daily_snapshot", day)
    assert k1 == k2
    assert k1 != daily_idempotency_key("ai_health", day)
    assert k1 != daily_idempotency_key("daily_snapshot", date(2026, 9, 12))


def test_daily_key_is_scoped_to_project():
    from app.execution.scheduler import daily_idempotency_key

    day = date(2026, 9, 13)
    first, second = uuid.uuid4(), uuid.uuid4()
    assert daily_idempotency_key("ai_health", day, first) != daily_idempotency_key(
        "ai_health", day, second
    )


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

    jobs = (await db_session.execute(select(ExecutionJob))).scalars().all()
    assert {job.action for job in jobs} == {ExecutionJobAction.scheduled_task.value}
    assert {job.lineage_status for job in jobs} == {"system"}
    assert {job.payload["project_id"] for job in jobs} == {str(project_id)}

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


class _SessionFactory:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return _SessionContext(self.session)


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


@pytest.mark.asyncio
async def test_scheduler_persists_bounded_daily_and_sweep_windows(db_session):
    await _project(db_session)
    now = datetime(2026, 9, 28, 10, 7, tzinfo=UTC)
    factory = _SessionFactory(db_session)

    first_count = await run_scheduler_once(factory, now=now, catch_up_days=2)
    second_count = await run_scheduler_once(factory, now=now, catch_up_days=2)
    assert first_count == 7  # 2 days × 2 daily kinds, today × 2, one sweep window
    assert second_count == 0
    jobs = (await db_session.execute(select(ExecutionJob))).scalars().all()
    assert len(jobs) == 7
    assert all(job.action == ExecutionJobAction.scheduled_task.value for job in jobs)
    assert all(job.lineage_status == "system" for job in jobs)


@pytest.mark.asyncio
async def test_worker_executes_scheduled_snapshot_with_job_result_atomically(
    db_session, seed_project
):
    from app.execution.worker import run_worker_poll_once

    sprint = Sprint(project_id=seed_project.id, name="daily", status="active")
    db_session.add(sprint)
    await db_session.flush()
    created, _ = await enqueue_scheduled_job(
        db_session,
        project_id=seed_project.id,
        kind="daily_snapshot",
        day=date(2026, 9, 28),
    )
    assert created
    await db_session.commit()

    executed = await run_worker_poll_once(
        _SessionFactory(db_session), "scheduled-worker"
    )
    assert executed == 1
    job = (await db_session.execute(select(ExecutionJob))).scalar_one()
    snapshot = (
        await db_session.execute(
            select(SprintSnapshot).where(SprintSnapshot.sprint_id == sprint.id)
        )
    ).scalar_one()
    assert job.status == ExecutionJobStatus.succeeded.value
    assert snapshot.snapshot_date == date(2026, 9, 28)


@pytest.mark.asyncio
async def test_expired_scheduled_job_can_be_recovered_after_worker_restart(db_session):
    project_id = await _project(db_session)
    created, _ = await enqueue_scheduled_job(
        db_session,
        project_id=project_id,
        kind="daily_snapshot",
        day=date(2026, 9, 28),
    )
    assert created
    job = (await db_session.execute(select(ExecutionJob))).scalar_one()
    token = uuid.uuid4()
    job.status = ExecutionJobStatus.running.value
    job.lease_owner = "old-worker"
    job.lease_token = token
    job.lease_expires_at = datetime.now(UTC) - timedelta(minutes=5)
    job.attempt_count = 1
    db_session.add(ExecutionAttempt(
        job_id=job.id,
        attempt=1,
        lease_token=token,
        lease_owner="old-worker",
        status=ExecutionJobStatus.running.value,
    ))
    await db_session.commit()

    from app.execution.recovery import requeue_expired_job

    requeued = await requeue_expired_job(db_session, job_id=job.id, backoff_seconds=0)
    await db_session.commit()
    await db_session.refresh(job)
    assert requeued is True
    assert job.status == ExecutionJobStatus.pending.value
    assert job.lease_token is None


@pytest.mark.asyncio
async def test_project_sweep_preserves_workspace_during_pending_approval(
    db_session, seed_user, seed_project, tmp_path, monkeypatch
):
    from app.core.config import get_settings
    from app.models.agent_run import AgentRun, AgentRunStatus
    from app.models.approval import ApprovalRequest, ApprovalStatus
    from app.scheduler.workspace_sweeper import sweep_workspaces

    root = tmp_path / "workspaces"
    root.mkdir()
    workspace = root / "run-pending-approval"
    workspace.mkdir()
    settings = get_settings().code_agent
    monkeypatch.setattr(settings, "workspace_root", str(root))
    monkeypatch.setattr(settings, "approval_window_hours", 24)
    monkeypatch.setattr(settings, "terminal_observation_window_hours", 1)

    now = datetime(2026, 9, 28, 12, 0, tzinfo=UTC)
    approval = ApprovalRequest(
        project_id=seed_project.id,
        entity_type="custom",
        title="Awaiting review",
        status=ApprovalStatus.pending.value,
        requester_id=seed_user.id,
    )
    db_session.add(approval)
    await db_session.flush()
    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="preserve evidence while approval is open",
        status=AgentRunStatus.awaiting_approval.value,
        approval_request_id=approval.id,
        workspace_path=str(workspace),
    )
    run.created_at = now - timedelta(hours=12)
    inconsistent_terminal_run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="preserve workspace while referenced by a pending approval",
        status=AgentRunStatus.completed.value,
        approval_request_id=approval.id,
        workspace_path=str(root / "run-terminal-pending-approval"),
        finished_at=now - timedelta(hours=2),
    )
    (root / "run-terminal-pending-approval").mkdir()
    db_session.add(run)
    db_session.add(inconsistent_terminal_run)
    await db_session.flush()

    stats = await sweep_workspaces(
        db=db_session, project_id=seed_project.id, now=now
    )
    assert stats["auto_rejected"] == 0
    assert stats["deleted_dirs"] == 0
    assert workspace.exists()
    assert run.status == AgentRunStatus.awaiting_approval.value
    assert approval.status == ApprovalStatus.pending.value
