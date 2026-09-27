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
from app.ai.agents.runtime import AgentRuntime
from app.ai.providers.base import AIProvider
from app.approvals.schemas import ApprovalDecision
from app.approvals.service import ApprovalService
from app.core.config import get_settings
from app.core.database import Base
from app.execution.worker import run_worker_poll_once
from app.models.execution_job import ExecutionAttempt, ExecutionJob
from app.models.agent_run import AgentRun, ContextBundle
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
@pytest.mark.ai_native_event
@pytest.mark.ai_native_i05
async def test_agent_run_retry_keeps_the_original_task_bundle(db_session, monkeypatch):
    from app.execution.retry import retry_failed_job
    from app.models.execution_job import ExecutionJobStatus
    from app.work_items.access import WorkItemPrincipal

    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    owner = User(username="bundle-owner", email="bundle-owner@example.test")
    db_session.add(owner)
    await db_session.flush()
    project = Project(name="bundle", key="BUNDLE", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()
    item = WorkItem(
        title="Original brief",
        description="Original intent",
        project_id=project.id,
        reporter_id=owner.id,
        owner_id=owner.id,
        execution_constraints="Only update the target module",
        acceptance_items=[{"id": "a1", "text": "Original acceptance"}],
    )
    db_session.add(item)
    await db_session.flush()

    run = await AgentService(db_session).start_run_background(
        user=owner,
        project_id=project.id,
        work_item_id=item.id,
        goal="Implement the reviewed brief",
        max_steps=4,
    )
    assert run.context_bundle_id is not None
    original_bundle_id = run.context_bundle_id
    bundle = await db_session.get(ContextBundle, original_bundle_id)
    assert bundle is not None
    job = await db_session.scalar(select(ExecutionJob).where(
        ExecutionJob.agent_run_id == run.id,
    ))
    assert job is not None
    assert job.payload["context_bundle_id"] == str(original_bundle_id)
    assert job.payload["context_bundle_hash"] == bundle.input_hash

    item.title = "Edited after run creation"
    item.description = "Newer intent must only affect a new run"
    item.acceptance_items = [{"id": "a2", "text": "Newer acceptance"}]
    job.status = ExecutionJobStatus.failed.value
    job.error_code = "tool_timeout"
    await db_session.flush()

    await retry_failed_job(
        db_session, WorkItemPrincipal(owner), job.id, backoff_seconds=0,
    )
    await db_session.commit()
    await db_session.refresh(run)
    await db_session.refresh(bundle)

    assert run.context_bundle_id == original_bundle_id
    assert bundle.bundle["task"]["work_item"]["title"] == "Original brief"
    assert bundle.bundle["task"]["work_item"]["description"] == "Original intent"
    assert bundle.input_hash == job.payload["context_bundle_hash"]


@pytest.mark.asyncio
@pytest.mark.ai_native_event
@pytest.mark.ai_native_i05
async def test_agent_run_creation_freezes_api_key_scope_with_the_task_bundle(
    db_session, monkeypatch,
):
    from app.core.actor import ActorType
    from app.core.execution_context import (
        ExecutionContext, ExecutionScopes, reset_execution_context, set_execution_context,
    )
    from app.models.api_key import ApiKey

    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    owner = User(username="scoped-owner", email="scoped-owner@example.test")
    db_session.add(owner)
    await db_session.flush()
    project = Project(name="scoped", key="SCOPED", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()
    item = WorkItem(
        title="Bound task",
        description="The task input remains data under this scope.",
        project_id=project.id,
        reporter_id=owner.id,
        owner_id=owner.id,
    )
    key = ApiKey(
        name="restricted agent",
        key_hash=f"{uuid.uuid4().hex}{uuid.uuid4().hex}",
        key_prefix="rdtools_sk_test",
        user_id=owner.id,
        scope_projects=json.dumps([str(project.id)]),
        scope_entities=json.dumps(["tools:read"]),
    )
    db_session.add_all([item, key])
    await db_session.flush()
    context_token = set_execution_context(ExecutionContext(
        user_id=owner.id,
        actor_type=ActorType(owner.actor_type),
        entrypoint="mcp",
        scopes=ExecutionScopes.from_lists([str(project.id)], ["tools:read"]),
        api_key_id=key.id,
    ))
    try:
        run = await AgentService(db_session).start_run_background(
            user=owner,
            project_id=project.id,
            work_item_id=item.id,
            goal="Implement the bounded task",
            max_steps=3,
        )
    finally:
        reset_execution_context(context_token)

    bundle = await db_session.get(ContextBundle, run.context_bundle_id)
    assert run.authorization_snapshot == {
        "initiator_user_id": str(owner.id),
        "api_key_id": str(key.id),
        "scope_projects": [str(project.id)],
        "scope_entities": ["tools:read"],
        "projects_are_restricted": True,
        "entities_are_restricted": True,
    }
    assert bundle.bundle["authorization"]["initiator_credential_id"] == str(key.id)
    assert all(not action["mutating"] for action in bundle.bundle["allowed_actions"])
    job = await db_session.scalar(select(ExecutionJob).where(
        ExecutionJob.agent_run_id == run.id,
    ))
    assert job.payload["context_bundle_hash"] == bundle.input_hash


@pytest.mark.asyncio
@pytest.mark.ai_native_event
@pytest.mark.ai_native_i05
async def test_agent_worker_rechecks_revoked_key_before_tool_effect(db_session, monkeypatch):
    from app.ai.agents.tools import get_tool
    from app.ai.service import AIService
    from app.execution.checkpoints import CheckpointError
    from app.models.api_key import ApiKey

    owner = User(username="auth-owner", email="auth-owner@example.test")
    db_session.add(owner)
    await db_session.flush()
    project = Project(name="auth", key="AUTH", owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()
    key = ApiKey(
        name="run key",
        key_hash=f"{uuid.uuid4().hex}{uuid.uuid4().hex}",
        key_prefix="rdtools_sk_test",
        user_id=owner.id,
        scope_projects=json.dumps([str(project.id)]),
        scope_entities=json.dumps(["tools:read", "tools:write"]),
    )
    db_session.add(key)
    await db_session.flush()
    snapshot = {
        "initiator_user_id": str(owner.id),
        "api_key_id": str(key.id),
        "scope_projects": [str(project.id)],
        "scope_entities": ["tools:read", "tools:write"],
        "projects_are_restricted": True,
        "entities_are_restricted": True,
    }
    run = AgentRun(
        project_id=project.id,
        user_id=owner.id,
        goal="read-only request",
        status="running",
        authorization_snapshot=snapshot,
    )
    db_session.add(run)
    await db_session.flush()
    service = AIService(provider=ApprovalProvider(project.id), db=db_session, current_user=owner)
    runtime = AgentRuntime(service.provider, service=service)
    AgentService(db_session)._configure_checkpoints(run, service, runtime)
    effect_calls = []

    async def record_effect(tool, service, arguments):
        effect_calls.append(tool.name)
        return "ok"

    monkeypatch.setattr("app.ai.agents.tools.call_tool", record_effect)
    key.scope_entities = json.dumps(["tools:read"])
    await db_session.flush()
    tool_executor = runtime.tool_executor
    assert tool_executor is not None

    with pytest.raises(CheckpointError, match="scope 不允许该工具"):
        await tool_executor(0, get_tool("create_work_item"), {
            "project_id": str(project.id), "title": "should not be created",
        })

    assert effect_calls == []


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


@pytest_asyncio.fixture
async def paused_run_with_scoped_key(queued_run, monkeypatch):
    _, sessions, job_id = queued_run
    from app.execution.input_identity import agent_input_hash
    from app.models.api_key import ApiKey

    async with sessions() as db:
        job = await db.get(ExecutionJob, job_id)
        run = await db.get(AgentRun, job.agent_run_id)
        key = ApiKey(
            name="approval key",
            key_hash=f"{uuid.uuid4().hex}{uuid.uuid4().hex}",
            key_prefix="rdtools_sk_test",
            user_id=run.user_id,
            scope_projects=json.dumps([str(run.project_id)]),
            scope_entities=json.dumps(["tools:write"]),
        )
        db.add(key)
        await db.flush()
        snapshot = {
            "initiator_user_id": str(run.user_id),
            "api_key_id": str(key.id),
            "scope_projects": [str(run.project_id)],
            "scope_entities": ["tools:write"],
            "projects_are_restricted": True,
            "entities_are_restricted": True,
        }
        run.authorization_snapshot = snapshot
        run.input_version = agent_input_hash(
            goal=run.goal, context=run.context, max_steps=job.payload["max_steps"],
            project_id=run.project_id, work_item_id=run.work_item_id,
            repository_id=run.repository_id, user_id=run.user_id,
            authorization_snapshot=snapshot,
        )
        job.payload = {**job.payload, "input_hash": run.input_version}
        provider = ApprovalProvider(job.project_id)
        await db.commit()
        run_id = run.id
        user_id = run.user_id
        key_id = key.id

    monkeypatch.setattr("app.ai.agents.service._get_provider", lambda: provider)
    assert await run_worker_poll_once(sessions, "keyed-initial-worker") == 1
    async with sessions() as db:
        run = await db.get(AgentRun, run_id)
        assert run.status == "awaiting_approval"
        return sessions, run_id, run.approval_request_id, user_id, provider, key_id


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
@pytest.mark.ai_native_event
@pytest.mark.ai_native_i05
async def test_revoked_key_during_approval_blocks_the_approved_effect(
    paused_run_with_scoped_key,
):
    sessions, run_id, approval_id, user_id, provider, key_id = paused_run_with_scoped_key
    from app.models.api_key import ApiKey

    async with sessions() as db:
        user = await db.get(User, user_id)
        await ApprovalService(db).decide_approval(
            approval_id, ApprovalDecision(status=ApprovalStatus.approved), user,
        )
        key = await db.get(ApiKey, key_id)
        key.is_active = False
        await db.commit()

    assert await run_worker_poll_once(sessions, "revoked-approval-worker") == 1

    async with sessions() as db:
        run = await db.get(AgentRun, run_id)
        job = await db.scalar(select(ExecutionJob).where(
            ExecutionJob.idempotency_key == f"approval_resume:{approval_id}",
        ))
        approval = await db.get(ApprovalRequest, approval_id)
        assert run.status == "failed" and run.error_code == "permission_denied"
        assert job.status == "failed" and job.error_code == "permission_denied"
        assert approval.status == "approved"
        assert await db.scalar(select(func.count()).select_from(WorkItem)) == 0
        assert provider.calls == 1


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
        assert run.error_code == "permission_denied"
        job = await db.scalar(select(ExecutionJob).where(ExecutionJob.idempotency_key == f"approval_resume:{approval_id}"))
        assert job.status == "failed"
        assert job.error_code == "permission_denied"
        assert provider.calls == 1
