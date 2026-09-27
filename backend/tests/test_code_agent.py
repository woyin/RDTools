"""Integration tests for the coding-agent (ACP) feature.

Verifies the three requirements end-to-end with a mock ACP agent:
  1. project code config (GitHub URL clone path + local directory path)
  2. ACP invocation + agent selection
  3. long-run handling (timeout + cancellation)
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.code_agent.service import CodeAgentError, CodeAgentService, _LIVE_RUNS
from app.core.config import ACPAgentConfig, CodeAgentConfig, get_settings
from app.core.database import Base
from app.models.coding_agent_run import (
    CodingAgentRun,
    CodingAgentRunEvent,
    CodingAgentRunStatus,
)
from app.models.ai_usage import AIUsageRecord
from app.models.project import Project
from app.models.repository import Repository
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.execution_job import ExecutionJob
from app.models.execution_job import ExecutionAttempt
from app.models.delivery_artifact import DeliveryArtifact
from sqlalchemy import select
from app.execution.worker import run_worker_poll_once
from app.execution.jobs import claim_due_job
from app.execution.recovery import requeue_expired_job
from app.execution.events_stream import append_run_event, events_after_seq
import shutil


def _make_git_repo() -> Path:
    d = tempfile.mkdtemp()
    repo = Path(d) / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "README.md").write_text("hello\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    return repo


def _mock_cfg(mode: str = "ok") -> ACPAgentConfig:
    env = {**os.environ, "RDTOOLS_MOCK_MODE": mode, "PYTHONUNBUFFERED": "1"}
    return ACPAgentConfig(
        name=f"mock-{mode}",
        transport="stdio",
        command=sys.executable,
        args=["-m", "app.code_agent._mock_agent"],
        env=env,
        enabled=True,
    )


@pytest.mark.asyncio
async def test_coding_run_rejects_work_item_with_unresolved_required_clarifications(
    db, user, local_repo
):
    item = WorkItem(
        project_id=local_repo.project_id,
        reporter_id=user.id,
        title="Blocked work item",
        clarification_questions=[{
            "id": "question-1",
            "question": "Which user role should have access?",
            "answer": None,
            "required": True,
        }],
    )
    db.add(item)
    await db.flush()

    with pytest.raises(CodeAgentError, match="尚有未解决的必答澄清问题") as caught:
        await CodeAgentService(db).start_run(
            user=user,
            repository_id=local_repo.id,
            prompt="implement this",
            work_item_id=item.id,
        )

    assert caught.value.status_code == 409


@pytest_asyncio.fixture
async def engine(tmp_path):
    # A file-based DB so the request session and the background task session
    # share the same data (in-memory SQLite is per-connection).
    db_file = tmp_path / "code_agent_test.db"
    eng = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def db(engine):
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        yield session


@pytest_asyncio.fixture
async def user(db: AsyncSession) -> User:
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", email=f"{uuid.uuid4().hex[:6]}@x.test")
    db.add(u)
    await db.flush()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def project(db: AsyncSession, user: User) -> Project:
    p = Project(name="P", key=f"K{uuid.uuid4().hex[:4].upper()}", owner_id=user.id)
    db.add(p)
    await db.flush()
    await db.refresh(p)
    return p


@pytest_asyncio.fixture
async def local_repo(db: AsyncSession, project: Project) -> Repository:
    repo = _make_git_repo()
    r = Repository(
        project_id=project.id, name="local", url="", local_path=str(repo), default_branch="main"
    )
    db.add(r)
    await db.flush()
    await db.refresh(r)
    yield r
    # cleanup temp handled by OS; repo path under tempfile.mkdtemp


@pytest_asyncio.fixture(autouse=True)
def enable_code_agent(monkeypatch, engine, tmp_path):
    cfg = CodeAgentConfig(
        enabled=True,
        default_agent="mock",
        default_timeout_seconds=60,
        agents={
            "mock": _mock_cfg("ok"),
            "mock-hang": _mock_cfg("hang"),
            "mock-slow": _mock_cfg("slow"),
            "mock-usage": _mock_cfg("usage"),
        },
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "code_agent", cfg)
    monkeypatch.setattr(
        settings.delivery, "artifact_storage_root", str(tmp_path / "delivery-artifacts"),
    )
    # Inject the file-based session factory so background tasks see the same data.
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(CodeAgentService, "_session_factory", factory)
    yield
    _LIVE_RUNS.clear()


async def _wait_terminal(engine, run_id, timeout=30):
    """Poll in fresh sessions until the run reaches a terminal status."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    for _ in range(timeout * 2):
        async with factory() as s:
            run = await s.get(CodingAgentRun, run_id)
            if run and run.status not in {
                CodingAgentRunStatus.pending.value,
                CodingAgentRunStatus.running.value,
            }:
                return run
        await asyncio.sleep(0.5)
    raise AssertionError(f"run {run_id} never terminated")


@pytest.mark.asyncio
async def test_list_agents(db):
    svc = CodeAgentService(db)
    names = [a.name for a in svc.list_agents()]
    assert "mock" in names and "mock-hang" in names


@pytest.mark.asyncio
async def test_disabled_rejects(db, user, local_repo, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "code_agent", CodeAgentConfig(enabled=False))
    svc = CodeAgentService(db)
    with pytest.raises(Exception):
        await svc.start_run(user=user, repository_id=local_repo.id, prompt="x")


@pytest.mark.asyncio
@pytest.mark.ai_native_event
@pytest.mark.ai_native_delivery
async def test_local_dir_run_completes_with_diff(engine, db, user, local_repo):
    """Req 1+2: local directory config + ACP round-trip, diff captured."""
    svc = CodeAgentService(db)
    run = await svc.start_run(user=user, repository_id=local_repo.id, prompt="add a file")
    assert run.status == CodingAgentRunStatus.pending.value
    await db.commit()  # background task needs the row committed
    run = await _wait_terminal(engine, run.id)
    assert run.status == CodingAgentRunStatus.completed.value, (run.status, run.error)
    assert run.summary, run.summary
    assert run.diff and "README.md" in run.diff, run.diff
    assert '"new_file.py"' in (run.changed_files or ""), run.changed_files
    artifact = await db.scalar(select(DeliveryArtifact).where(
        DeliveryArtifact.run_id == run.id,
    ))
    assert artifact is not None
    assert artifact.trust_source == "trusted_runner"
    assert artifact.repository_id == local_repo.id
    assert artifact.project_id == local_repo.project_id
    assert artifact.input_version == run.input_version
    assert artifact.manifest["files"]
    assert "new_file.py" in {entry["path"] for entry in artifact.manifest["files"]}
    # events persisted
    evts = run.events or []
    kinds = [e.kind for e in evts]
    assert "done" in kinds, kinds
    durable_events = await events_after_seq(db, run_id=run.id)
    event_types = [event.type for event in durable_events]
    assert event_types[:2] == ["queued", "started"]
    assert event_types[-1] == "done"
    assert all(event_type == "step" for event_type in event_types[2:-1])
    assert [event.seq for event in durable_events] == list(range(1, len(durable_events) + 1))
    assert all(event.attempt == 1 for event in durable_events)


@pytest.mark.asyncio
async def test_durable_dispatch_persists_run_and_job_without_local_task(db, user, local_repo, monkeypatch):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    operation_id = uuid.uuid4()
    run = await CodeAgentService(db).start_run(
        user=user, repository_id=local_repo.id, prompt="durable request",
        operation_id=operation_id,
    )
    repeated = await CodeAgentService(db).start_run(
        user=user, repository_id=local_repo.id, prompt="durable request",
        operation_id=operation_id,
    )
    assert repeated.id == run.id
    with pytest.raises(CodeAgentError, match="不同的编码输入"):
        await CodeAgentService(db).start_run(
            user=user, repository_id=local_repo.id, prompt="changed request",
            operation_id=operation_id,
        )
    assert run.status == "pending"
    assert run.id not in _LIVE_RUNS
    job = await db.scalar(select(ExecutionJob).where(ExecutionJob.coding_run_id == run.id))
    assert job is not None
    assert job.action == "coding_run"
    assert job.lineage_status == "bound"
    await db.commit()


@pytest.mark.asyncio
async def test_durable_coding_http_request_is_claimed_and_executed(
    engine, db, user, local_repo, monkeypatch,
):
    import httpx

    from app.core.database import get_db
    from app.core.deps import get_current_user
    from app.main import app

    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)

    async def override_db():
        yield db

    async def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    operation_id = uuid.uuid4()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            response = await client.post("/api/v1/code-agent/runs", json={
                "repository_id": str(local_repo.id),
                "prompt": "add a file",
                "operation_id": str(operation_id),
            })
        assert response.status_code == 201, response.text
        run_id = uuid.UUID(response.json()["id"])
        job = await db.scalar(select(ExecutionJob).where(
            ExecutionJob.coding_run_id == run_id,
        ))
        assert job is not None and job.status == "pending"
        assert run_id not in _LIVE_RUNS
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    assert await run_worker_poll_once(session_factory, "http-coding-worker") == 1
    async with session_factory() as reader:
        run = await reader.get(CodingAgentRun, run_id)
        job = await reader.scalar(select(ExecutionJob).where(
            ExecutionJob.coding_run_id == run_id,
        ))
        assert run is not None and run.status == "completed"
        assert job is not None and job.status == "succeeded"


@pytest.mark.asyncio
@pytest.mark.ai_native_delivery
async def test_worker_executes_durable_coding_job_in_attempt_workspace(engine, db, user, local_repo, monkeypatch):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    run = await CodeAgentService(db).start_run(
        user=user, repository_id=local_repo.id, prompt="add a file",
    )
    seed_workspace = Path(run.workspace_path)
    await db.commit()
    assert await run_worker_poll_once(async_sessionmaker(engine, expire_on_commit=False), "coding-worker") == 1
    async with async_sessionmaker(engine, expire_on_commit=False)() as reader:
        persisted_run = await reader.get(CodingAgentRun, run.id)
        job = await reader.scalar(select(ExecutionJob).where(ExecutionJob.coding_run_id == run.id))
        attempt = await reader.scalar(select(ExecutionAttempt).where(ExecutionAttempt.job_id == job.id))
        artifact = await reader.scalar(select(DeliveryArtifact).where(
            DeliveryArtifact.run_id == run.id,
        ))
        assert job.status == "succeeded", (job.error_code, job.error_detail, persisted_run.error)
        assert persisted_run.status == "completed"
        assert attempt.workspace_path != str(seed_workspace)
        assert Path(attempt.workspace_path).is_dir()
        assert '"new_file.py"' in (persisted_run.changed_files or "")
        assert artifact is not None
        assert artifact.trust_source == "trusted_runner"
        assert artifact.attempt_id == attempt.id
        assert artifact.attempt == attempt.attempt
        assert artifact.work_item_id == persisted_run.work_item_id
        assert artifact.repository_id == local_repo.id
        assert artifact.input_version == persisted_run.input_version
        usage = await reader.scalar(select(AIUsageRecord).where(
            AIUsageRecord.subject_id == str(run.id),
        ))
        assert usage is not None
        assert usage.cost_usd is None
        assert usage.measurement_status == "acp_session_usage_unreported"
        assert usage.attempt_id == attempt.id


@pytest.mark.asyncio
async def test_worker_persists_one_cumulative_acp_cost_per_coding_attempt(
    engine, db, user, local_repo, monkeypatch,
):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    run = await CodeAgentService(db).start_run(
        user=user,
        repository_id=local_repo.id,
        prompt="report structured usage",
        agent_name="mock-usage",
    )
    await db.commit()

    assert await run_worker_poll_once(async_sessionmaker(engine, expire_on_commit=False), "usage-worker") == 1

    async with async_sessionmaker(engine, expire_on_commit=False)() as reader:
        persisted_run = await reader.get(CodingAgentRun, run.id)
        job = await reader.scalar(select(ExecutionJob).where(ExecutionJob.coding_run_id == run.id))
        attempt = await reader.scalar(select(ExecutionAttempt).where(ExecutionAttempt.job_id == job.id))
        records = list((await reader.scalars(select(AIUsageRecord).where(
            AIUsageRecord.subject_id == str(run.id),
        ))).all())
        assert persisted_run is not None and persisted_run.status == "completed"
        assert persisted_run.summary == "finished; reported cost USD 999.99"
        assert len(records) == 1
        usage = records[0]
        assert usage.call_id == f"acp:{run.id}:attempt:1"
        assert usage.provider == "coding_agent"
        assert usage.model == "mock-usage"
        assert usage.cost_usd == Decimal("0.42")
        assert usage.measurement_status == "acp_session_usd_tokens_unknown"
        assert usage.prompt_tokens == usage.completion_tokens == usage.total_tokens == 0
        assert usage.job_id == job.id
        assert usage.attempt_id == attempt.id
        usage_events = list((await reader.scalars(select(CodingAgentRunEvent).where(
            CodingAgentRunEvent.run_id == run.id,
            CodingAgentRunEvent.kind == "usage",
        ))).all())
        assert len(usage_events) == 2
        assert '"used": 120' in usage_events[0].payload
        assert '"size": 4096' in usage_events[0].payload


@pytest.mark.asyncio
@pytest.mark.ai_native_event
@pytest.mark.ai_native_i05
async def test_worker_sends_the_original_frozen_work_item_to_acp(
    engine, db, user, local_repo, tmp_path, monkeypatch,
):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    capture = tmp_path / "captured-prompt.json"
    get_settings().code_agent.agents["mock"].env["RDTOOLS_MOCK_CAPTURE_PROMPT"] = str(capture)
    item = WorkItem(
        project_id=local_repo.project_id,
        reporter_id=user.id,
        owner_id=user.id,
        target_repository_id=local_repo.id,
        title="Frozen implementation request",
        description="Original text that belongs in the frozen coding input.",
        execution_constraints="Only change the authentication module.",
        acceptance_items=[{"id": "a1", "text": "Original acceptance condition."}],
    )
    db.add(item)
    await db.flush()
    await CodeAgentService(db).start_run(
        user=user,
        repository_id=local_repo.id,
        prompt="Implement the work item.",
        work_item_id=item.id,
    )
    item.description = "Edited after the coding run was created."
    await db.commit()

    assert await run_worker_poll_once(async_sessionmaker(engine, expire_on_commit=False), "frozen-coder") == 1

    payload = capture.read_text()
    assert "Original text that belongs in the frozen coding input." in payload
    assert "Edited after the coding run was created." not in payload


@pytest.mark.asyncio
@pytest.mark.ai_native_event
@pytest.mark.ai_native_i05
async def test_worker_rejects_revoked_key_before_reading_frozen_coding_context(
    engine, db, user, local_repo, tmp_path, monkeypatch,
):
    from app.core.actor import ActorType
    from app.core.execution_context import (
        ExecutionContext, ExecutionScopes, reset_execution_context, set_execution_context,
    )
    from app.models.api_key import ApiKey

    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    capture = tmp_path / "should-not-reach-agent.json"
    get_settings().code_agent.agents["mock"].env["RDTOOLS_MOCK_CAPTURE_PROMPT"] = str(capture)
    key = ApiKey(
        name="coding key",
        key_hash=f"{uuid.uuid4().hex}{uuid.uuid4().hex}",
        key_prefix="rdtools_sk_test",
        user_id=user.id,
        scope_projects=f'["{local_repo.project_id}"]',
        scope_entities='["tools:write"]',
    )
    db.add(key)
    await db.flush()
    execution_context = ExecutionContext(
        user_id=user.id,
        actor_type=ActorType(user.actor_type),
        entrypoint="mcp",
        scopes=ExecutionScopes.from_lists(
            [str(local_repo.project_id)], ["tools:write"],
        ),
        api_key_id=key.id,
    )
    context_token = set_execution_context(execution_context)
    try:
        item = WorkItem(
            project_id=local_repo.project_id,
            reporter_id=user.id,
            owner_id=user.id,
            target_repository_id=local_repo.id,
            title="Private coding request",
            description="This frozen brief must not be read after key revocation.",
        )
        db.add(item)
        await db.flush()
        run = await CodeAgentService(db).start_run(
            user=user, repository_id=local_repo.id,
            prompt="Implement the private request.", work_item_id=item.id,
        )
    finally:
        reset_execution_context(context_token)
    key.is_active = False
    await db.commit()

    assert await run_worker_poll_once(
        async_sessionmaker(engine, expire_on_commit=False), "revoked-coder",
    ) == 1

    assert not capture.exists()
    async with async_sessionmaker(engine, expire_on_commit=False)() as reader:
        persisted_run = await reader.get(CodingAgentRun, run.id)
        job = await reader.scalar(select(ExecutionJob).where(
            ExecutionJob.coding_run_id == run.id,
        ))
        assert persisted_run.status == "failed"
        assert job.status == "failed"
        assert job.error_code == "permission_denied"


@pytest.mark.asyncio
@pytest.mark.ai_native_event
@pytest.mark.ai_native_i05
async def test_recovered_coding_job_keeps_old_workspace_and_uses_new_attempt_dir(
    engine, db, user, local_repo, tmp_path, monkeypatch,
):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    capture = tmp_path / "retried-coding-prompt.json"
    get_settings().code_agent.agents["mock"].env["RDTOOLS_MOCK_CAPTURE_PROMPT"] = str(capture)
    item = WorkItem(
        project_id=local_repo.project_id,
        reporter_id=user.id,
        owner_id=user.id,
        target_repository_id=local_repo.id,
        title="Recoverable coding request",
        description="The retry must keep this original brief.",
    )
    db.add(item)
    await db.flush()
    run = await CodeAgentService(db).start_run(
        user=user, repository_id=local_repo.id, prompt="add a file",
        work_item_id=item.id,
    )
    seed = Path(run.workspace_path)
    job = await db.scalar(select(ExecutionJob).where(ExecutionJob.coding_run_id == run.id))
    first = await claim_due_job(db, worker_id="crashed-coder", lease_seconds=-1)
    first_path = seed.parent / f"{run.id}-attempt-1"
    shutil.copytree(seed, first_path)
    (first_path / "preserved.txt").write_text("interrupted workspace")
    first_attempt = await db.scalar(select(ExecutionAttempt).where(
        ExecutionAttempt.job_id == job.id,
        ExecutionAttempt.lease_token == first.lease_token,
    ))
    first_attempt.workspace_path = str(first_path)
    run.status = "running"
    await append_run_event(
        db, run_id=run.id, type="started", payload={"status": "running"}, attempt=1,
    )
    item.description = "A later edit must not replace the retry input."
    await db.commit()

    assert await requeue_expired_job(db, job_id=job.id, backoff_seconds=0)
    await db.commit()
    assert await run_worker_poll_once(async_sessionmaker(engine, expire_on_commit=False), "replacement-coder") == 1
    async with async_sessionmaker(engine, expire_on_commit=False)() as reader:
        attempts = list(await reader.scalars(select(ExecutionAttempt).where(
            ExecutionAttempt.job_id == job.id,
        ).order_by(ExecutionAttempt.attempt)))
        persisted_run = await reader.get(CodingAgentRun, run.id)
        persisted_job = await reader.get(ExecutionJob, job.id)
        assert persisted_job.status == "succeeded" and persisted_job.attempt_count == 2
        assert attempts[0].workspace_path == str(first_path)
        assert Path(attempts[0].workspace_path).joinpath("preserved.txt").read_text() == "interrupted workspace"
        assert attempts[1].workspace_path != attempts[0].workspace_path
        assert Path(attempts[1].workspace_path).is_dir()
        assert persisted_run.status == "completed"
        captured_prompt = capture.read_text()
        assert "The retry must keep this original brief." in captured_prompt
        assert "A later edit must not replace the retry input." not in captured_prompt
        durable_events = await events_after_seq(reader, run_id=run.id)
        assert [event.seq for event in durable_events] == list(
            range(1, len(durable_events) + 1)
        )
        assert any(event.type == "started" and event.attempt == 1 for event in durable_events)
        assert any(event.type == "started" and event.attempt == 2 for event in durable_events)


@pytest.mark.asyncio
async def test_timeout_handling(engine, db, user, local_repo, monkeypatch):
    """Req 3: long-running agent that hangs is stopped by the timeout."""
    svc = CodeAgentService(db)
    run = await svc.start_run(
        user=user, repository_id=local_repo.id, prompt="x", agent_name="mock-hang",
        timeout_seconds=3,
    )
    await db.commit()
    run = await _wait_terminal(engine, run.id, timeout=15)
    assert run.status == CodingAgentRunStatus.timed_out.value, (run.status, run.error)


@pytest.mark.asyncio
async def test_cancellation(db, user, local_repo, monkeypatch):
    """Req 3: explicit cancel stops a slow run and frees the live handle."""
    svc = CodeAgentService(db)
    run = await svc.start_run(
        user=user, repository_id=local_repo.id, prompt="x", agent_name="mock-slow",
        timeout_seconds=60,
    )
    await db.commit()  # background task needs the row committed
    # let it start
    await asyncio.sleep(0.6)
    cancelled = await svc.cancel_run(run.id, user)
    assert cancelled.status == CodingAgentRunStatus.cancelled.value
    # live handle cleaned up
    await asyncio.sleep(2)
    assert run.id not in _LIVE_RUNS


@pytest.mark.asyncio
async def test_capture_changes_does_not_pollute_git_index(tmp_path):
    """Regression: _capture_changes must NOT stage intent-to-add (git add -N)
    on the repository — that would dirty the user's real index for a
    local-path repo. It must be read-only."""
    import subprocess as _sp
    from app.code_agent.service import CodeAgentService

    repo = tmp_path / "repo"
    repo.mkdir()
    _sp.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    _sp.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
    _sp.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "README.md").write_text("hi\n")
    _sp.run(["git", "add", "."], cwd=repo, check=True)
    _sp.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)

    svc = CodeAgentService(db=None)
    # Create an untracked file + modify a tracked one.
    (repo / "new_file.py").write_text("print('hi')\n")
    (repo / "README.md").write_text("hi world\n")

    diff, changed = await svc._capture_changes(repo, None)
    assert "README.md" in changed and "new_file.py" in changed

    # The index must NOT have staged the untracked file (no intent-to-add).
    status = _sp.run(
        ["git", "status", "--porcelain"],
        cwd=repo, capture_output=True, text=True, check=True,
    ).stdout
    # untracked shows as "?? new_file.py" (not "A  new_file.py"); modified as " M README.md".
    assert not any(line.startswith("A ") for line in status.splitlines()), status

@pytest.mark.asyncio
async def test_remote_clone_rejects_non_https_url(db, user, project):
    repo = Repository(
        project_id=project.id,
        name="unsafe",
        url="file:///etc",
        local_path=None,
        default_branch="main",
    )
    db.add(repo)
    await db.flush()
    svc = CodeAgentService(db)
    with pytest.raises(Exception, match="HTTPS URL"):
        await svc.start_run(user=user, repository_id=repo.id, prompt="x")

@pytest.mark.asyncio
async def test_sse_agent_rejects_private_endpoint():
    from app.code_agent.acp_client import _SSEACP

    client = _SSEACP("http://127.0.0.1:9999", {})
    try:
        with pytest.raises(ValueError, match="私有网络"):
            await client.start()
    finally:
        await client.close()


# --- R04: internal delegation interface ---------------------------------------


@pytest.mark.asyncio
async def test_start_run_internal_reuses_explicit_workspace(db, user, local_repo, tmp_path):
    """Explicit workspace reuse: no second clone, run points at the given path."""
    svc = CodeAgentService(db)
    reuse = tmp_path / "reused-ws"
    reuse.mkdir()
    run = await svc.start_run_internal(
        user=user,
        repository_id=local_repo.id,
        prompt="reuse my workspace",
        agent_name="mock",
        workspace_path=str(reuse),
        mode="inline",
    )
    assert run.workspace_path == str(reuse)
    assert run.status == CodingAgentRunStatus.completed.value
    assert run.parent_run_id is None


@pytest.mark.asyncio
async def test_start_run_internal_records_parent_lineage(db, user, local_repo):
    from app.models.agent_run import AgentRun

    svc = CodeAgentService(db)
    parent = AgentRun(
        project_id=local_repo.project_id,
        user_id=user.id,
        goal="root run",
        status="completed",
    )
    db.add(parent)
    await db.flush()
    child = await svc.start_run_internal(
        user=user,
        repository_id=local_repo.id,
        prompt="delegated child",
        agent_name="mock",
        parent_run_id=parent.id,
        mode="inline",
    )
    assert child.parent_run_id == parent.id
    assert child.work_item_id is None


@pytest.mark.asyncio
async def test_inline_mode_completes_within_the_call(db, user, local_repo):
    """Inline delegation blocks until terminal; result visible after return."""
    svc = CodeAgentService(db)
    run = await svc.start_run_internal(
        user=user,
        repository_id=local_repo.id,
        prompt="inline task",
        agent_name="mock",
        mode="inline",
    )
    assert run.status == CodingAgentRunStatus.completed.value
    # No leaked live handles after inline execution.
    assert run.id not in _LIVE_RUNS
