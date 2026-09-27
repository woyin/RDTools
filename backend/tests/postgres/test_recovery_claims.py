"""Expired work must cross recovery policy before a worker can claim it."""

import uuid
import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.ai.agents.service import AgentService
from app.core.config import get_settings
from app.execution.jobs import claim_due_job
from app.models.execution_job import ExecutionJob
from app.models.execution_job import ExecutionAttempt
from app.models.agent_run import AgentRunStep
from app.models.agent_run import AgentRun
from app.models.project import Project
from app.models.user import User


async def enqueue(sessions, monkeypatch):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    async with sessions() as db:
        user = User(username="recover", email="recover@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="recover", key="RECOVER", owner_id=user.id)
        db.add(project)
        await db.flush()
        run = await AgentService(db).start_run_background(
            user=user, project_id=project.id, goal="original intent", context="original context",
            operation_id=str(uuid.uuid4()), max_steps=4,
        )
        job = await db.scalar(select(ExecutionJob).where(ExecutionJob.agent_run_id == run.id))
        return job.id, run.id


@pytest.mark.asyncio
async def test_claim_never_reclaims_expired_work_without_recovery(pg_session_factory, monkeypatch):
    job_id, _ = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        first = await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        assert first.id == job_id
        first_token = first.lease_token
        await db.commit()
    async with pg_session_factory() as db:
        assert await claim_due_job(db, worker_id="replacement") is None
        job = await db.get(ExecutionJob, job_id)
        assert job.lease_token == first_token
        assert job.attempt_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("step_status", ["intent_recorded", "effect_started", "needs_verification"])
@pytest.mark.parametrize("entrypoint", ["scan", "requeue"])
async def test_expired_external_effect_is_persisted_for_reconciliation(pg_session_factory, monkeypatch, step_status, entrypoint):
    from app.execution.recovery import recover_expired_jobs, requeue_expired_job

    job_id, run_id = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        db.add(AgentRunStep(run_id=run_id, index=0, tool="open_pr", classification="external_unsafe",
                            step_status=step_status, operation_id=uuid.uuid4(), input_hash="a" * 64))
        await db.commit()
    async with pg_session_factory() as db:
        if entrypoint == "requeue":
            assert await requeue_expired_job(db, job_id=job_id) is False
        else:
            verdicts = await recover_expired_jobs(db)
            assert verdicts[0]["recovery"] == "reconciliation_required"
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == "failed"
        assert job.error_code == "reconciliation_required"
        assert job.attempt_count == 1
        assert await claim_due_job(db, worker_id="replacement") is None
        assert await recover_expired_jobs(db) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["unproven_write", "changed_input", "exhausted_attempts"])
async def test_recovery_rejects_unproven_or_over_budget_retry(pg_session_factory, monkeypatch, failure):
    from app.execution.recovery import requeue_expired_job

    job_id, run_id = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        job = await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        if failure == "unproven_write":
            db.add(AgentRunStep(run_id=run_id, index=0, tool="create_work_item",
                                arguments_json="{}", classification="idempotent_write",
                                step_status="intent_recorded"))
        elif failure == "changed_input":
            job.payload = {**job.payload, "goal": "changed after enqueue"}
        else:
            job.attempt_count = 3
        await db.commit()
    async with pg_session_factory() as db:
        assert await requeue_expired_job(db, job_id=job_id, backoff_seconds=0) is False
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == "failed"
        assert job.error_code == {
            "unproven_write": "reconciliation_required",
            "changed_input": "input_mismatch",
            "exhausted_attempts": "retry_exhausted",
        }[failure]
        assert await claim_due_job(db, worker_id="replacement") is None


@pytest.mark.asyncio
async def test_concurrent_safe_recovery_preserves_input_and_closes_old_attempt(pg_session_factory, monkeypatch):
    from app.execution.recovery import requeue_expired_job

    job_id, _ = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        first = await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        original_payload = dict(first.payload)
        old_token = first.lease_token
        await db.commit()
    barrier = asyncio.Barrier(2)

    async def recover():
        async with pg_session_factory() as db:
            await barrier.wait()
            result = await requeue_expired_job(db, job_id=job_id, backoff_seconds=0)
            await db.commit()
            return result

    results = await asyncio.wait_for(asyncio.gather(recover(), recover()), 5)
    assert sum(results) == 1
    async with pg_session_factory() as db:
        second = await claim_due_job(db, worker_id="replacement")
        assert second.id == job_id
        assert second.payload == original_payload
        assert second.attempt_count == 2
        assert second.lease_token != old_token
        old_attempt = await db.scalar(select(ExecutionAttempt).where(ExecutionAttempt.lease_token == old_token))
        assert old_attempt.finished_at is not None
        assert old_attempt.error_code == "lease_expired"


@pytest.mark.asyncio
@pytest.mark.parametrize("run_status,job_status", [
    ("completed", "succeeded"), ("awaiting_approval", "awaiting_approval"),
    ("failed", "failed"), ("cancelled", "cancelled"),
])
async def test_recovery_reuses_terminal_or_paused_run_without_another_attempt(
    pg_session_factory, monkeypatch, run_status, job_status,
):
    from app.execution.recovery import requeue_expired_job

    job_id, run_id = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        run = await db.get(AgentRun, run_id)
        run.status = run_status
        run.answer = "Persisted result"
        run.error_code = "provider_auth" if run_status == "failed" else None
        await db.commit()
    async with pg_session_factory() as db:
        assert await requeue_expired_job(db, job_id=job_id, backoff_seconds=0) is False
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == job_status
        assert job.attempt_count == 1
        assert await claim_due_job(db, worker_id="replacement") is None


@pytest.mark.asyncio
async def test_recovery_backoff_grows_and_cancel_wins_before_requeue(pg_session_factory, monkeypatch):
    from app.execution.jobs import database_now
    from app.execution.recovery import requeue_expired_job, recover_expired_jobs

    job_id, _ = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        await claim_due_job(db, worker_id="worker-1", lease_seconds=-1)
        await db.commit()
    async with pg_session_factory() as db:
        assert await requeue_expired_job(db, job_id=job_id)
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        first_backoff = (job.available_at - await database_now(db)).total_seconds()
        assert 25 <= first_backoff <= 30
        job.available_at = await database_now(db) - timedelta(seconds=1)
        await db.commit()
    async with pg_session_factory() as db:
        await claim_due_job(db, worker_id="worker-2", lease_seconds=-1)
        await db.commit()
    async with pg_session_factory() as db:
        assert await requeue_expired_job(db, job_id=job_id)
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        second_backoff = (job.available_at - await database_now(db)).total_seconds()
        assert 55 <= second_backoff <= 60
        job.available_at = await database_now(db) - timedelta(seconds=1)
        await db.commit()
    async with pg_session_factory() as db:
        await claim_due_job(db, worker_id="worker-3", lease_seconds=-1)
        job = await db.get(ExecutionJob, job_id)
        job.cancel_requested = True
        await db.commit()
    async with pg_session_factory() as db:
        await recover_expired_jobs(db)
        await db.commit()
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == "cancelled" and job.attempt_count == 3
        assert await claim_due_job(db, worker_id="worker-4") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["uncertain_external", "safe_restart"])
async def test_worker_classifies_expired_job_before_running_original_input(
    pg_session_factory, monkeypatch, kind,
):
    from sqlalchemy import func
    from app.ai.providers.base import AIProvider
    from app.execution.jobs import database_now
    from app.execution.worker import run_worker_poll_once
    from app.models.work_item import WorkItem

    job_id, run_id = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        if kind == "uncertain_external":
            db.add(AgentRunStep(run_id=run_id, index=0, tool="open_pr",
                                classification="external_unsafe", step_status="effect_started",
                                operation_id=uuid.uuid4(), input_hash="a" * 64))
        await db.commit()

    class Provider(AIProvider):
        seen = None

        async def chat_completion(self, messages, **kwargs):
            self.seen = messages
            return '{"final":true,"answer":"resumed original run"}'

        async def stream_completion(self, messages, **kwargs):
            yield await self.chat_completion(messages, **kwargs)

    provider = Provider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    assert await run_worker_poll_once(pg_session_factory, "replacement") == 0
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        if kind == "uncertain_external":
            assert job.status == "failed" and job.error_code == "reconciliation_required"
            assert await db.scalar(select(func.count()).select_from(WorkItem)) == 0
            assert provider.seen is None
            return
        assert job.status == "pending" and job.attempt_count == 1
        assert job.lease_token is None
        assert job.available_at > await database_now(db)
        # Advance the database due time instead of sleeping through backoff.
        job.available_at = await database_now(db) - timedelta(seconds=1)
        await db.commit()
    assert await run_worker_poll_once(pg_session_factory, "replacement") == 1
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        run = await db.get(AgentRun, run_id)
        assert job.status == "succeeded" and job.attempt_count == 2
        assert run.status == "completed" and run.answer == "resumed original run"
        assert "original intent" in provider.seen[1]["content"]
        assert "original context" in provider.seen[1]["content"]


@pytest.mark.asyncio
async def test_worker_restart_replays_completed_step_evidence_without_repeating_tool(
    pg_session_factory, monkeypatch,
):
    import json
    from app.ai.providers.base import AIProvider
    from app.execution.jobs import database_now
    from app.execution.worker import run_worker_poll_once

    job_id, run_id = await enqueue(pg_session_factory, monkeypatch)

    class InterruptedProvider(AIProvider):
        def __init__(self):
            self.calls = 0
            self.blocked = asyncio.Event()

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"thought": "DO_NOT_PERSIST_REASONING", "action": {
                    "tool": "clarify_requirement", "arguments": {"requirement_text": "系统很慢"}}, "final": False})
            if self.calls == 2:
                return '{"questions":["响应时间目标是多少？"]}'
            self.blocked.set()
            await asyncio.Event().wait()

        async def stream_completion(self, messages, **kwargs):
            yield await self.chat_completion(messages, **kwargs)

    interrupted = InterruptedProvider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: interrupted)
    old_worker = asyncio.create_task(run_worker_poll_once(pg_session_factory, "old-worker", lease_seconds=30))
    try:
        await asyncio.wait_for(interrupted.blocked.wait(), 5)
        old_worker.cancel()
        await asyncio.gather(old_worker, return_exceptions=True)
        async with pg_session_factory() as db:
            step = await db.scalar(select(AgentRunStep).where(AgentRunStep.run_id == run_id))
            assert step.step_status == "completed" and step.index == 0
            assert step.thought is None
            job = await db.get(ExecutionJob, job_id)
            job.lease_expires_at = await database_now(db) - timedelta(seconds=1)
            await db.commit()
    finally:
        old_worker.cancel()
        await asyncio.gather(old_worker, return_exceptions=True)

    class FinishingProvider(AIProvider):
        seen = None
        calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            self.seen = messages
            return '{"final":true,"answer":"completed from saved evidence"}'

        async def stream_completion(self, messages, **kwargs):
            yield await self.chat_completion(messages, **kwargs)

    finishing = FinishingProvider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: finishing)
    assert await run_worker_poll_once(pg_session_factory, "new-worker") == 0
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        job.available_at = await database_now(db) - timedelta(seconds=1)
        await db.commit()
    assert await run_worker_poll_once(pg_session_factory, "new-worker") == 1
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        run = await db.get(AgentRun, run_id)
        steps = list(await db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run_id)
                                      .order_by(AgentRunStep.index)))
        assert job.status == "succeeded" and job.attempt_count == 2
        assert run.answer == "completed from saved evidence"
        assert [(step.index, step.tool) for step in steps] == [(0, "clarify_requirement"), (1, None)]
        assert finishing.calls == 1
        assert any("响应时间目标" in message["content"] for message in finishing.seen)


@pytest.mark.asyncio
async def test_worker_replays_only_saved_safe_intent_then_continues_original_run(
    pg_session_factory, monkeypatch,
):
    import json
    from app.ai.providers.base import AIProvider
    from app.execution.jobs import database_now
    from app.execution.worker import run_worker_poll_once

    job_id, run_id = await enqueue(pg_session_factory, monkeypatch)

    class CrashingProvider(AIProvider):
        entered = asyncio.Event()
        calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"action": {"tool": "clarify_requirement",
                              "arguments": {"requirement_text": "系统很慢"}}, "final": False})
            self.entered.set()
            await asyncio.Event().wait()

        async def stream_completion(self, messages, **kwargs):
            yield await self.chat_completion(messages, **kwargs)

    first_provider = CrashingProvider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: first_provider)
    worker = asyncio.create_task(run_worker_poll_once(pg_session_factory, "old-worker", lease_seconds=30))
    try:
        await asyncio.wait_for(first_provider.entered.wait(), 5)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        async with pg_session_factory() as db:
            step = await db.scalar(select(AgentRunStep).where(AgentRunStep.run_id == run_id))
            assert step.step_status == "intent_recorded" and step.operation_id is not None
            original_operation = step.operation_id
            job = await db.get(ExecutionJob, job_id)
            job.lease_expires_at = await database_now(db) - timedelta(seconds=1)
            await db.commit()
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)

    class ResumeProvider(AIProvider):
        calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return '{"questions":["响应时间目标是多少？"]}'
            return '{"final":true,"answer":"resumed from intent"}'

        async def stream_completion(self, messages, **kwargs):
            yield await self.chat_completion(messages, **kwargs)

    provider = ResumeProvider()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    assert await run_worker_poll_once(pg_session_factory, "replacement") == 0
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        job.available_at = await database_now(db) - timedelta(seconds=1)
        await db.commit()
    assert await run_worker_poll_once(pg_session_factory, "replacement") == 1
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        steps = list(await db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run_id)
                                      .order_by(AgentRunStep.index)))
        assert job.status == "succeeded" and job.attempt_count == 2
        assert [(step.index, step.tool) for step in steps] == [(0, "clarify_requirement"), (1, None)]
        assert steps[0].operation_id == original_operation and steps[0].step_status == "completed"
        attempts = list(await db.scalars(select(ExecutionAttempt).where(ExecutionAttempt.job_id == job_id)
                                         .order_by(ExecutionAttempt.attempt)))
        assert steps[0].attempt_id == attempts[0].id
        assert steps[0].effect_attempt_id == attempts[1].id
        assert "响应时间目标" in steps[0].observation
        assert provider.calls == 2


@pytest.mark.asyncio
async def test_recovery_uses_persisted_final_step_when_run_terminal_write_was_lost(
    pg_session_factory, monkeypatch,
):
    from app.execution.jobs import database_now
    from app.execution.worker import run_worker_poll_once

    job_id, run_id = await enqueue(pg_session_factory, monkeypatch)
    async with pg_session_factory() as db:
        await claim_due_job(db, worker_id="dead-worker", lease_seconds=-1)
        db.add(AgentRunStep(run_id=run_id, index=0, tool=None,
                            observation="Persisted final result", step_status="completed"))
        run = await db.get(AgentRun, run_id)
        run.step_count = 1
        await db.commit()

    def unexpected_provider():
        raise AssertionError("model regenerated a completed final answer")

    monkeypatch.setattr("app.ai.agents.service._get_provider", unexpected_provider)
    assert await run_worker_poll_once(pg_session_factory, "replacement") == 0
    async with pg_session_factory() as db:
        job = await db.get(ExecutionJob, job_id)
        job.available_at = await database_now(db) - timedelta(seconds=1)
        await db.commit()
    assert await run_worker_poll_once(pg_session_factory, "replacement") == 1
    async with pg_session_factory() as db:
        run = await db.get(AgentRun, run_id)
        job = await db.get(ExecutionJob, job_id)
        assert run.status == "completed" and run.answer == "Persisted final result"
        assert job.status == "succeeded"
        steps = list(await db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run_id)))
        assert len(steps) == 1
