"""Long-running workers are exercised against independent PostgreSQL sessions."""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import select

from app.ai.agents.service import AgentService
from app.ai.providers.base import AIProvider
from app.core.config import get_settings
from app.execution.jobs import JobLease, JobLeaseError, claim_due_job
from app.execution.worker import run_worker_poll_once
from app.models.agent_run import AgentRun
from app.models.approval import ApprovalRequest
from app.models.work_item import WorkItem
from app.models.execution_job import ExecutionJob
from app.models.project import Project
from app.models.user import User


class BlockedProvider(AIProvider):
    def __init__(self, response=None):
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.calls = 0
        self.response = response or {"final": True, "answer": "completed after waiting"}

    async def chat_completion(self, messages, **kwargs):
        self.calls += 1
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        return json.dumps(self.response)

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


async def enqueue(sessions, monkeypatch):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    async with sessions() as db:
        user = User(username="long-worker", email="long-worker@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="long-worker", key="LONG", owner_id=user.id)
        db.add(project)
        await db.flush()
        run = await AgentService(db).start_run_background(user=user, project_id=project.id,
                                                         goal="long-running model call")
        return run.id


@pytest.mark.asyncio
async def test_long_model_call_keeps_lease_across_two_periods(pg_session_factory, monkeypatch):
    run_id = await enqueue(pg_session_factory, monkeypatch)
    provider = BlockedProvider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    worker = asyncio.create_task(run_worker_poll_once(pg_session_factory, "worker-a", lease_seconds=1))
    try:
        await asyncio.wait_for(provider.entered.wait(), 3)
        await asyncio.sleep(2.2)
        async with pg_session_factory() as db:
            stolen = await claim_due_job(db, worker_id="worker-b")
            assert stolen is None
            await db.commit()
        provider.release.set()
        assert await asyncio.wait_for(worker, 3) == 1
        async with pg_session_factory() as db:
            run = await db.get(AgentRun, run_id)
            job = await db.scalar(select(ExecutionJob).where(ExecutionJob.agent_run_id == run_id))
            assert run.status == "completed"
            assert job.status == "succeeded"
            assert job.attempt_count == 1
        assert provider.calls == 1
    finally:
        provider.release.set()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("next_action", ["final", "tool"])
async def test_replaced_lease_cannot_persist_steps_or_terminal_run(pg_session_factory, monkeypatch, next_action):
    run_id = await enqueue(pg_session_factory, monkeypatch)
    response = None if next_action == "final" else {
        "action": {"tool": "read_file", "arguments": {"project_id": str(uuid.uuid4()), "path": "README.md"}},
    }
    provider = BlockedProvider(response)
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    # The provider returns before the next heartbeat, so this exercises the
    # write fence rather than relying on eventual cancellation by renewal.
    worker = asyncio.create_task(run_worker_poll_once(pg_session_factory, "old-worker", lease_seconds=30))
    try:
        await asyncio.wait_for(provider.entered.wait(), 3)
        async with pg_session_factory() as db:
            job = await db.scalar(select(ExecutionJob).where(ExecutionJob.agent_run_id == run_id))
            job.lease_token = uuid.uuid4()
            job.lease_owner = "replacement-worker"
            await db.commit()
        provider.release.set()
        with pytest.raises(JobLeaseError):
            await asyncio.wait_for(worker, 3)
        async with pg_session_factory() as db:
            run = await db.get(AgentRun, run_id)
            assert run.status == "running"
            assert run.finished_at is None
            assert run.steps == []
    finally:
        provider.release.set()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_lost_lease_cancels_a_blocked_model_call(pg_session_factory, monkeypatch):
    run_id = await enqueue(pg_session_factory, monkeypatch)
    provider = BlockedProvider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    worker = asyncio.create_task(run_worker_poll_once(pg_session_factory, "old-worker", lease_seconds=1))
    try:
        await asyncio.wait_for(provider.entered.wait(), 3)
        async with pg_session_factory() as db:
            job = await db.scalar(select(ExecutionJob).where(ExecutionJob.agent_run_id == run_id))
            job.lease_token = uuid.uuid4()
            job.lease_owner = "replacement-worker"
            await db.commit()
        with pytest.raises(JobLeaseError):
            await asyncio.wait_for(worker, 3)
        assert provider.cancelled.is_set()
        async with pg_session_factory() as db:
            run = await db.get(AgentRun, run_id)
            assert run.finished_at is None
            assert run.steps == []
    finally:
        provider.release.set()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_cancel_request_stops_blocked_model_call_before_terminal_state(
    pg_session_factory, monkeypatch,
):
    from app.execution.jobs import CancellationOutcome, request_run_cancel
    from app.models.execution_job import ExecutionAttempt, ExecutionJobAction

    run_id = await enqueue(pg_session_factory, monkeypatch)
    provider = BlockedProvider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    worker = asyncio.create_task(
        run_worker_poll_once(pg_session_factory, "cancel-worker", lease_seconds=30)
    )
    try:
        await asyncio.wait_for(provider.entered.wait(), 3)
        async with pg_session_factory() as db:
            outcome = await request_run_cancel(
                db, run_id=run_id, action=ExecutionJobAction.agent_run,
            )
            await db.commit()
        assert outcome == CancellationOutcome.cancel_requested

        assert await asyncio.wait_for(worker, 3) == 1
        assert provider.cancelled.is_set()

        async with pg_session_factory() as db:
            run = await db.get(AgentRun, run_id)
            job = await db.scalar(select(ExecutionJob).where(
                ExecutionJob.agent_run_id == run_id,
            ))
            attempt = await db.scalar(select(ExecutionAttempt).where(
                ExecutionAttempt.job_id == job.id,
            ))
            assert run.status == "cancelled"
            assert job.status == "cancelled" and job.cancel_requested
            assert job.finished_cancel is not None
            assert attempt.status == "cancelled" and attempt.finished_at is not None
    finally:
        provider.release.set()
        if not worker.done():
            worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_durable_worker_rejects_cross_project_coding_request(pg_session_factory, monkeypatch):
    run_id = await enqueue(pg_session_factory, monkeypatch)
    provider = BlockedProvider({"action": {"tool": "drive_coding_agent", "arguments": {
        "project_id": str(uuid.uuid4()), "prompt": "must use managed coding",
    }}})
    provider.release.set()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    assert await run_worker_poll_once(pg_session_factory, "worker-a") == 1
    async with pg_session_factory() as db:
        run = await db.get(AgentRun, run_id)
        assert run.status == "failed"
        assert run.error_code == "operation_scope_mismatch"


@pytest.mark.asyncio
async def test_approval_resume_with_lost_lease_cannot_create_an_item(pg_session_factory, monkeypatch):
    from datetime import UTC, datetime
    from app.approvals.resume import resume_agent_run

    run_id = await enqueue(pg_session_factory, monkeypatch)
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    async with pg_session_factory() as db:
        run = await db.get(AgentRun, run_id)
        approval = ApprovalRequest(
            project_id=run.project_id, requester_id=run.user_id, approver_id=run.user_id,
            entity_type="custom", entity_id=run.id, title="Approved create",
            status="approved", decided_at=datetime.now(UTC).replace(tzinfo=None),
            payload_json=json.dumps({"tool": "create_work_item", "arguments": {
                "project_id": str(run.project_id), "title": "Must not be created",
            }}),
        )
        db.add(approval)
        await db.flush()
        run.status = "awaiting_approval"
        run.approval_request_id = approval.id
        await db.commit()
        user_id, approval_id = run.user_id, approval.id
        claimed = await claim_due_job(db, worker_id="old-worker")
        old_lease = JobLease(claimed.id, claimed.lease_token, "old-worker")
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, old_lease.job_id)
        job.lease_token = uuid.uuid4()
        job.lease_owner = "replacement-worker"
        await db.commit()
    async with pg_session_factory() as db:
        with pytest.raises(JobLeaseError):
            await resume_agent_run(run_id=run_id, approval_id=approval_id, user_id=user_id,
                                   session=db, lease=old_lease)
    async with pg_session_factory() as db:
        assert list(await db.scalars(select(WorkItem))) == []
        run = await db.get(AgentRun, run_id)
        assert run.status == "awaiting_approval"
