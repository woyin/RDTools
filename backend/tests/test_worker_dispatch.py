"""Worker boundaries use separate sessions over a real on-disk database."""

from contextlib import asynccontextmanager
import json
from datetime import UTC, datetime, timedelta
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai.agents.service import AgentService
from app.ai.providers.base import AIProvider
from app.approvals.schemas import ApprovalDecision
from app.approvals.service import ApprovalService
from app.core.config import get_settings
from app.core.database import Base
from app.execution.worker import run_worker_poll_once
from app.models.execution_job import ExecutionAttempt, ExecutionJob
from app.models.agent_run import AgentRun
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.approval import ApprovalRequest, ApprovalStatus


class ApprovalProvider(AIProvider):
    def __init__(self, project_id):
        self.project_id = project_id
        self.calls = 0

    async def chat_completion(self, messages, **kwargs):
        self.calls += 1
        return json.dumps({"thought": "needs a human decision", "action": {
            "tool": "create_work_item", "arguments": {
                "project_id": str(self.project_id), "title": "Approved work",
            },
        }, "final": False})

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


@pytest_asyncio.fixture
async def queued_run(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'worker.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        user = User(username="worker-test", email="worker@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="worker", key="WORKER", owner_id=user.id)
        db.add(project)
        await db.flush()
        run = await AgentService(db).start_run_background(
            user=user, project_id=project.id, goal="offline dispatch probe", max_steps=1
        )
        job_id = await db.scalar(select(ExecutionJob.id).where(ExecutionJob.agent_run_id == run.id))
    try:
        yield engine, sessions, job_id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_claim_survives_session_close_and_is_executable(queued_run):
    _, sessions, job_id = queued_run
    assert await run_worker_poll_once(sessions, "worker-a") == 1
    async with sessions() as reader:
        job = await reader.get(ExecutionJob, job_id)
        assert job.attempt_count == 1
        attempts = list(await reader.scalars(select(ExecutionAttempt).where(ExecutionAttempt.job_id == job_id)))
        assert len(attempts) == 1
        assert attempts[0].lease_token is not None
        assert attempts[0].lease_owner == "worker-a"
        assert attempts[0].finished_at is not None


@pytest.mark.asyncio
async def test_failed_claim_commit_never_opens_a_runner_session(queued_run):
    engine, sessions, job_id = queued_run

    class RejectCommit(AsyncSession):
        async def commit(self):
            raise RuntimeError("injected lease commit failure")

    failing_sessions = async_sessionmaker(engine, class_=RejectCommit, expire_on_commit=False)
    opened = 0

    @asynccontextmanager
    async def fail_commit():
        nonlocal opened
        opened += 1
        async with failing_sessions() as db:
            yield db

    with pytest.raises(RuntimeError, match="injected lease commit failure"):
        await run_worker_poll_once(fail_commit, "worker-a")
    assert opened == 1
    async with sessions() as reader:
        job = await reader.get(ExecutionJob, job_id)
        assert job.status == "pending"
        assert job.lease_token is None
        assert job.attempt_count == 0
        assert await reader.scalar(select(func.count()).select_from(ExecutionAttempt)) == 0


@pytest.mark.asyncio
async def test_failed_run_does_not_report_a_successful_job(queued_run):
    _, sessions, job_id = queued_run
    assert await run_worker_poll_once(sessions, "worker-a") == 1
    async with sessions() as reader:
        job = await reader.get(ExecutionJob, job_id)
        run = await reader.get(AgentRun, job.agent_run_id)
        assert run.status == "failed", job.error_detail  # fixed Provider exhausts its one step
        assert job.status == "failed"
        assert job.error_code == "run_failed"
        assert job.attempts[0].status == "failed"


@pytest.mark.asyncio
async def test_pending_job_rejects_changed_input_before_model_call(queued_run, monkeypatch):
    _, sessions, job_id = queued_run

    def fail_provider():
        raise AssertionError("changed input must not reach the model")

    monkeypatch.setattr("app.ai.agents.service._get_provider", fail_provider)
    async with sessions() as db:
        job = await db.get(ExecutionJob, job_id)
        job.payload = {**job.payload, "goal": "different intent"}
        await db.commit()
    assert await run_worker_poll_once(sessions, "worker-a") == 1
    async with sessions() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == "failed" and job.error_code == "input_mismatch"


@pytest.mark.asyncio
async def test_worker_database_failure_does_not_persist_credentials(queued_run, caplog):
    from sqlalchemy import text

    engine, sessions, job_id = queued_run
    secret = "private-worker-error-value"
    async with engine.begin() as connection:
        await connection.execute(text("""CREATE TRIGGER reject_running BEFORE UPDATE ON execution_jobs
            WHEN NEW.status = 'running'
            BEGIN SELECT RAISE(ABORT, 'password=private-worker-error-value'); END"""))
    assert await run_worker_poll_once(sessions, "failure-worker") == 1
    async with sessions() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == "failed"
        assert secret not in job.error_detail
        assert secret not in caplog.text


@pytest.mark.asyncio
async def test_waiting_for_approval_is_neither_failure_nor_success(queued_run, monkeypatch):
    _, sessions, job_id = queued_run
    async with sessions() as reader:
        job = await reader.get(ExecutionJob, job_id)
        provider = ApprovalProvider(job.project_id)
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    assert await run_worker_poll_once(sessions, "worker-a") == 1
    async with sessions() as reader:
        job = await reader.get(ExecutionJob, job_id)
        run = await reader.get(AgentRun, job.agent_run_id)
        assert run.status == "awaiting_approval"
        assert run.finished_at is None
        assert job.status == "awaiting_approval"
        assert job.error_code is None
        assert job.attempts[0].status == "awaiting_approval"
        assert job.attempts[0].finished_at is not None
    assert await run_worker_poll_once(sessions, "worker-b") == 0
    assert provider.calls == 1


@pytest_asyncio.fixture
async def paused_run(queued_run, monkeypatch):
    _, sessions, job_id = queued_run
    async with sessions() as db:
        job = await db.get(ExecutionJob, job_id)
        provider = ApprovalProvider(job.project_id)
        run_id = job.agent_run_id
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    await run_worker_poll_once(sessions, "initial-worker")
    async with sessions() as db:
        run = await db.get(AgentRun, run_id)
        assert run.status == "awaiting_approval"
        return sessions, run_id, run.approval_request_id, run.user_id, provider


@pytest.mark.asyncio
async def test_approved_worker_executes_only_the_approved_tool_once(paused_run):
    sessions, run_id, approval_id, user_id, provider = paused_run
    async with sessions() as db:
        user = await db.get(User, user_id)
        service = ApprovalService(db)
        for _ in range(2):
            await service.decide_approval(approval_id, ApprovalDecision(status=ApprovalStatus.approved), user)
        await db.commit()
    assert await run_worker_poll_once(sessions, "resume-worker") == 1
    assert await run_worker_poll_once(sessions, "duplicate-worker") == 0
    async with sessions() as db:
        run = await db.get(AgentRun, run_id)
        assert run.status == "completed"
        assert run.finished_at is not None
        items = list(await db.scalars(select(WorkItem)))
        assert [item.title for item in items] == ["Approved work"]
        assert provider.calls == 1  # no model restart, especially no empty goal
        job = await db.scalar(select(ExecutionJob).where(ExecutionJob.idempotency_key == f"approval_resume:{approval_id}"))
        assert job.status == "succeeded"
        assert job.attempt_count == 1
        approval = await db.get(ApprovalRequest, approval_id)
        assert approval.status == "approved"


@pytest.mark.asyncio
@pytest.mark.parametrize("invalidity", ["pending", "cancelled", "expired", "superseded"])
async def test_stale_or_unapproved_resume_cannot_execute_a_tool(paused_run, invalidity):
    sessions, run_id, approval_id, user_id, provider = paused_run
    async with sessions() as db:
        user = await db.get(User, user_id)
        approval = await ApprovalService(db).decide_approval(
            approval_id, ApprovalDecision(status=ApprovalStatus.approved), user,
        )
        run = await db.get(AgentRun, run_id)
        # Change the persisted facts after enqueue but before the worker reads
        # them: a queued request is never a substitute for current authority.
        if invalidity in {"pending", "cancelled"}:
            approval.status = invalidity
        elif invalidity == "expired":
            run.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=25)
        else:
            run.approval_request_id = uuid.uuid4()
        await db.commit()
    assert await run_worker_poll_once(sessions, "resume-worker") == 1
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 0
        job = await db.scalar(select(ExecutionJob).where(ExecutionJob.idempotency_key == f"approval_resume:{approval_id}"))
        assert job.status == "failed"
        assert job.error_code == ("approval_expired" if invalidity == "expired" else "approval_invalid")
        assert provider.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value,code", [
    ("kind", "unknown", "unsupported_job_kind"),
    ("user_id", "not-a-uuid", "invalid_job_payload"),
])
async def test_invalid_dispatch_fails_without_calling_the_model(queued_run, monkeypatch, field, value, code):
    _, sessions, job_id = queued_run
    async with sessions() as db:
        job = await db.get(ExecutionJob, job_id)
        job.payload = {**job.payload, field: value}
        provider = ApprovalProvider(job.project_id)
        await db.commit()
    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    assert await run_worker_poll_once(sessions, "worker-a") == 1
    async with sessions() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job.status == "failed"
        assert job.error_code == code
        assert job.attempts[0].finished_at is not None
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_approval_does_not_lend_the_approvers_permissions_to_the_initiator(paused_run):
    sessions, run_id, approval_id, _, provider = paused_run
    async with sessions() as db:
        approver = User(username="admin-reviewer", email="admin-reviewer@example.test", role="admin")
        db.add(approver)
        await db.flush()
        run = await db.get(AgentRun, run_id)
        project = await db.get(Project, run.project_id)
        project.owner_id = approver.id  # original initiator no longer has project access
        await ApprovalService(db).decide_approval(
            approval_id, ApprovalDecision(status=ApprovalStatus.approved), approver,
        )
        await db.commit()
    assert await run_worker_poll_once(sessions, "resume-worker") == 1
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 0
        approval = await db.get(ApprovalRequest, approval_id)
        assert approval.status == "approved"
        run = await db.get(AgentRun, run_id)
        assert run.status == "failed"
        assert run.error_code == "tool_error"
        job = await db.scalar(select(ExecutionJob).where(ExecutionJob.idempotency_key == f"approval_resume:{approval_id}"))
        assert job.status == "failed"
        assert job.error_code == "tool_error"
        assert provider.calls == 1
