"""Job claim, heartbeat, and fenced completion on real PostgreSQL (R09).

Two independent worker connections race for due jobs: SKIP LOCKED keeps one
row from being leased twice, lease tokens fence completion, and a stale
worker can never overwrite the new owner's result.
"""

import uuid
import asyncio
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution_job import (
    ExecutionAttempt,
    ExecutionJob,
    ExecutionJobAction,
    ExecutionJobStatus,
)


async def _enqueue(db: AsyncSession, count: int = 1) -> list[uuid.UUID]:
    from app.execution.input_identity import agent_input_hash
    from app.models.project import Project
    from app.models.user import User
    from app.models.agent_run import AgentRun

    owner = User(
        username=f"jq-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"JQ-{uuid.uuid4().hex[:6]}",
        key=f"JQ{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    ids = []
    for index in range(count):
        goal = f"lease test {index}"
        digest = agent_input_hash(goal=goal, context=None, max_steps=8,
                                  project_id=project.id, work_item_id=None,
                                  repository_id=None, user_id=owner.id)
        run = AgentRun(project_id=project.id, user_id=owner.id, goal=goal,
                       execution_mode="durable", input_version=digest)
        db.add(run)
        await db.flush()
        job = ExecutionJob(
            project_id=project.id,
            agent_run_id=run.id,
            lineage_status="bound",
            action=ExecutionJobAction.agent_run.value,
            idempotency_key=f"intent-{uuid.uuid4().hex[:12]}",
            payload={"index": index, "run_id": str(run.id), "goal": goal,
                     "context": None, "project_id": str(project.id),
                     "user_id": str(owner.id), "max_steps": 8, "input_hash": digest},
        )
        db.add(job)
        ids.append(job)
    await db.flush()
    return [j.id for j in ids]


async def _fetch_job(db: AsyncSession, job_id):
    from app.models.execution_job import ExecutionJob as EJ

    return await db.get(EJ, job_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("offset_hours", [-1, 1])
async def test_worker_clock_skew_does_not_change_job_due_time_or_lease(pg_session, monkeypatch, offset_hours):
    from app.execution import jobs

    class SkewedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(hours=offset_hours)

    await _enqueue(pg_session)
    await pg_session.commit()
    monkeypatch.setattr(jobs, "datetime", SkewedClock)
    lease = await jobs.claim_due_job(pg_session, worker_id="skewed-worker")
    assert lease is not None
    await pg_session.commit()
    database_now = await pg_session.scalar(select(func.clock_timestamp()))
    assert 110 < (lease.lease_expires_at - database_now).total_seconds() <= 120
    assert await jobs.claim_due_job(pg_session, worker_id="other-worker") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["heartbeat", "mark_running", "complete"])
async def test_expired_lease_cannot_be_revived_or_write_an_outcome(pg_session, operation):
    from app.execution import jobs

    await _enqueue(pg_session)
    await pg_session.commit()
    lease = await jobs.claim_due_job(pg_session, worker_id="expired-worker", lease_seconds=-1)
    await pg_session.commit()
    if operation == "heartbeat":
        assert not await jobs.heartbeat(pg_session, job_id=lease.id, lease_token=lease.lease_token,
                                        worker_id="expired-worker")
    else:
        with pytest.raises(jobs.JobLeaseError):
            if operation == "mark_running":
                await jobs.mark_running(pg_session, job_id=lease.id, lease_token=lease.lease_token)
            else:
                await jobs.complete_job(pg_session, job_id=lease.id, lease_token=lease.lease_token,
                                        worker_id="expired-worker", succeeded=True)


@pytest.mark.asyncio
async def test_two_workers_never_share_a_lease(pg_session, pg_session_factory):
    """并发领取：同一任务只租给一个 worker，第二个领取下一个或拿不到。"""
    job_ids = await _enqueue(pg_session, 1)
    await pg_session.commit()

    lease_a = await __import__("app.execution.jobs", fromlist=["claim_due_job"]).claim_due_job(
        pg_session, worker_id="worker-a"
    )
    await pg_session.commit()

    async with pg_session_factory() as worker_b:
        lease_b = await __import__("app.execution.jobs", fromlist=["claim_due_job"]).claim_due_job(
            worker_b, worker_id="worker-b"
        )
        await worker_b.commit()

    assert lease_a is not None
    assert lease_b is None  # the single job cannot be leased twice

    row = await _fetch_job(pg_session, job_ids[0])
    assert row.lease_owner == "worker-a"
    assert row.lease_token is not None


@pytest.mark.asyncio
async def test_stale_worker_cannot_overwrite_new_result(pg_session, pg_session_factory):
    """过期租约恢复后：旧 token 的完成被拒绝，新结果保留。"""
    from app.execution.jobs import JobLeaseError, claim_due_job, complete_job

    job_ids = await _enqueue(pg_session, 1)
    await pg_session.commit()

    # Worker A claims, its lease expires without completing.
    lease_a = await claim_due_job(
        pg_session, worker_id="worker-a", lease_seconds=-1  # already expired
    )
    stale_token = lease_a.lease_token
    await pg_session.commit()

    # Recovery must explicitly classify/requeue before B may claim.
    from app.execution.recovery import requeue_expired_job
    async with pg_session_factory() as worker_b:
        assert await requeue_expired_job(worker_b, job_id=job_ids[0], backoff_seconds=0)
        await worker_b.commit()
        lease_b = await claim_due_job(worker_b, worker_id="worker-b")
        await worker_b.commit()
    assert lease_b.id == job_ids[0]
    assert lease_b.lease_token != stale_token

    # Stale A cannot complete; B's fenced completion lands.
    with pytest.raises(JobLeaseError):
        await complete_job(
            pg_session, job_id=job_ids[0], lease_token=stale_token,
            worker_id="worker-a", succeeded=True,
        )
    await pg_session.rollback()

    await complete_job(
        pg_session, job_id=job_ids[0], lease_token=lease_b.lease_token,
        worker_id="worker-b", succeeded=True,
    )
    await pg_session.commit()

    async with pg_session_factory() as verifier:
        row = await verifier.get(ExecutionJob, job_ids[0])
        assert row.status == ExecutionJobStatus.succeeded.value


@pytest.mark.asyncio
async def test_heartbeat_extends_only_for_token_owner(pg_session, pg_session_factory):
    from app.execution.jobs import claim_due_job, heartbeat

    job_ids = await _enqueue(pg_session, 1)
    await pg_session.commit()

    lease = await claim_due_job(pg_session, worker_id="worker-a", lease_seconds=60)
    await pg_session.commit()
    original_expiry = lease.lease_expires_at

    # Wrong token: rejected.
    assert (
        await heartbeat(pg_session, job_id=job_ids[0],
                        lease_token=uuid.uuid4(), worker_id="worker-a")
    ) is False
    # Right token: extended.
    assert (
        await heartbeat(pg_session, job_id=job_ids[0],
                        lease_token=lease.lease_token, worker_id="worker-a",
                        extend_seconds=600)
    ) is True
    await pg_session.commit()

    async with pg_session_factory() as verifier:
        row = await verifier.get(ExecutionJob, job_ids[0])
        assert row.lease_expires_at > original_expiry


@pytest.mark.asyncio
async def test_expired_lease_reclaimed_increments_attempts(pg_session, pg_session_factory):
    from app.execution.jobs import claim_due_job
    from app.execution.recovery import requeue_expired_job

    job_ids = await _enqueue(pg_session, 1)
    await pg_session.commit()

    first = await claim_due_job(pg_session, worker_id="worker-a", lease_seconds=-1)
    await pg_session.commit()
    assert first.attempt_count == 1

    async with pg_session_factory() as worker_b:
        assert await requeue_expired_job(worker_b, job_id=job_ids[0], backoff_seconds=0)
        await worker_b.commit()
        second = await claim_due_job(worker_b, worker_id="worker-b")
        await worker_b.commit()
    assert second is not None
    assert second.id == job_ids[0]
    assert second.attempt_count == 2

    attempts = (
        await pg_session.execute(
            select(ExecutionAttempt).where(ExecutionAttempt.job_id == job_ids[0])
        )
    ).scalars().all()
    assert len(attempts) == 2


@pytest.mark.asyncio
async def test_worker_concurrency_cap(pg_session, pg_session_factory):
    """并发上限：worker 达到上限后不再领取。"""
    from app.execution.jobs import claim_due_job

    await _enqueue(pg_session, 3)
    await pg_session.commit()

    first = await claim_due_job(pg_session, worker_id="cap-worker", max_concurrent=1)
    assert first is not None
    second = await claim_due_job(pg_session, worker_id="cap-worker", max_concurrent=1)
    assert second is None  # cap reached


@pytest.mark.asyncio
async def test_two_worker_pollers_execute_one_committed_claim(pg_session, pg_session_factory, monkeypatch):
    from app.ai.agents.service import AgentService
    from app.core.config import get_settings
    from app.execution.worker import run_worker_poll_once
    from app.models.project import Project
    from app.models.user import User

    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    owner = User(username=f"poll-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex}@example.test")
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(name="poll", key=f"P{uuid.uuid4().hex[:8]}", owner_id=owner.id)
    pg_session.add(project)
    await pg_session.flush()
    run = await AgentService(pg_session).start_run_background(user=owner, project_id=project.id, goal="offline worker probe", max_steps=1)
    executed = await asyncio.gather(
        run_worker_poll_once(pg_session_factory, "poll-a"),
        run_worker_poll_once(pg_session_factory, "poll-b"),
    )
    assert sum(executed) == 1
    async with pg_session_factory() as reader:
        job = await reader.scalar(select(ExecutionJob).where(ExecutionJob.agent_run_id == run.id))
        assert job.attempt_count == 1
        assert len(job.attempts) == 1
        assert job.attempts[0].finished_at is not None
