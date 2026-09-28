"""End-to-end vertical slice test (ADR-0001).

Drives the full ``AgentRuntime.run_events -> EventStreamService broadcast``
loop with a scripted AIProvider (no external LLM). Verifies:

* the runtime emits per-step events on the run's channel,
* steps are persisted to AgentRunStep rows,
* the approval gate fires for ``open_pr`` (``requires_approval=True``),
* the non-approval ``drive_coding_agent`` executes without prompting,
* the HTTP GET endpoint returns the run + steps to the client.

The slice is exercised at the service layer (one event loop, one DB
session) — the background-task wrapper in ``start_run_background`` is a
thin ``asyncio.create_task`` over the same code, covered by the SSE
endpoint test below.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from collections.abc import AsyncGenerator
from collections.abc import Iterable

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.ai.agents.service as svc_mod
from app.ai.agents.runtime import AgentRuntime
from app.ai.agents.service import AgentService
from app.ai.providers.base import AIProvider
from app.events.service import event_service
from app.main import app
from app.models.agent_run import AgentRun, AgentRunStep


class ScriptedProvider(AIProvider):
    def __init__(self, script: Iterable[str]):
        self._script = list(script)
        self._idx = 0

    async def chat_completion(self, messages, **kwargs) -> str:
        if self._idx >= len(self._script):
            return json.dumps(
                {"thought": "done", "action": None, "final": True, "answer": "收尾"}
            )
        msg = self._script[self._idx]
        self._idx += 1
        return msg

    async def stream_completion(self, messages, **kwargs) -> AsyncGenerator[str, None]:
        yield ""


def _react(*, tool=None, arguments=None, thought="t", final=False, answer=None) -> str:
    action = None
    if tool is not None:
        action = {"tool": tool, "arguments": arguments or {}}
    payload = {"thought": thought, "action": action, "final": final}
    if answer is not None:
        payload["answer"] = answer
    return json.dumps(payload)


async def _attach_approval_manifest(db_session, run, approval, monkeypatch):
    """Give manually seeded resume scenarios the same signed binding as a live run."""
    from app.approvals.manifest import (
        approved_manifest,
        build_approval_manifest,
        canonical_json,
        manifest_hash,
    )

    async def fixed_tree_digest(workspace_path):
        return "test-workspace-tree" if workspace_path else None

    monkeypatch.setattr(
        "app.approvals.manifest.workspace_tree_digest", fixed_tree_digest,
    )
    manifest = await build_approval_manifest(
        db_session,
        run,
        approval.payload,
        tree_digest=await fixed_tree_digest(run.workspace_path),
    )
    manifest = approved_manifest(
        manifest, approver_id=approval.approver_id, decided_at=approval.decided_at,
    )
    approval.approval_manifest_json = canonical_json(manifest)
    approval.approval_manifest_hash = manifest_hash(manifest)
    await db_session.flush()


async def _drive_service(db_session, seed_user, seed_project, *, goal, script):
    """Drive an AgentRun row through runtime.run_events + EventStreamService.

    Mirrors ``AgentService._drive_existing_run`` but reuses the caller's
    session so the test can observe persisted state synchronously.
    """
    from app.models.agent_run import AgentRun as AR
    from app.models.agent_run import AgentRunStatus as ModelStatus
    from datetime import datetime, timezone

    monkey_provider = ScriptedProvider(script)

    run = AR(
        project_id=seed_project.id if seed_project else None,
        user_id=seed_user.id,
        goal=goal,
        status=ModelStatus.running.value,
        started_at=datetime.now(timezone.utc),
    )
    db_session.add(run)
    await db_session.flush()

    service = AgentService(db_session)
    # Inject scripted provider into the service-level _drive_existing_run.
    original_get = svc_mod._get_provider
    svc_mod._get_provider = lambda: monkey_provider
    try:
        await service._drive_existing_run(
            run_id=run.id,
            user=seed_user,
            goal=goal,
            project_id=seed_project.id if seed_project else None,
            context=None,
            max_steps=8,
        )
    finally:
        svc_mod._get_provider = original_get
    await db_session.commit()
    return run


@pytest.mark.asyncio
async def test_slice_streams_steps_and_persists(db_session, seed_user, seed_project):
    """ReAct loop broadcasts step events + persists steps; status=completed."""
    channel = None
    received: list[dict] = []

    async def collect(ch):
        async for ev in event_service.subscribe(ch):
            received.append(ev)
            if ev.get("type") == "done":
                break

    # Pre-create the run row to know the channel, then drive it.
    from app.models.agent_run import AgentRun, AgentRunStatus as ModelStatus
    from datetime import datetime, timezone
    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="生成测试用例",
        status=ModelStatus.running.value,
        started_at=datetime.now(timezone.utc),
    )
    db_session.add(run)
    await db_session.flush()
    channel = str(run.id)
    collector = asyncio.create_task(collect(channel))

    script = [
        _react(tool="clarify_requirement", arguments={"requirement": "x"}),
        _react(final=True, answer="分析完毕：测试用例已生成"),
    ]
    provider = ScriptedProvider(script)
    from app.ai.service import AIService
    svc = AIService(provider=provider, db=db_session, current_user=seed_user)
    runtime = AgentRuntime(provider, service=svc, max_steps=8)

    persisted: list = []

    async def persist(step):
        row = AgentRunStep(
            run_id=run.id,
            index=step.index,
            thought=step.thought,
            tool=step.tool,
            arguments_json=json.dumps(step.arguments, ensure_ascii=False),
            observation=step.observation,
            error=step.error,
        )
        db_session.add(row)
        await db_session.flush()
        run.step_count = step.index + 1
        persisted.append(step)

    final_status = "failed"
    final_answer = ""
    async for event in runtime.run_events(goal="生成测试用例", on_step=persist):
        await event_service.broadcast(channel, event)
        if event.get("type") == "step" and event.get("final"):
            final_answer = event["step"].observation or ""
            final_status = "completed"
    run.status = final_status
    run.answer = final_answer
    await event_service.broadcast(channel, {"type": "done", "status": run.status})
    await db_session.commit()

    await asyncio.wait_for(collector, timeout=5)

    types = [e.get("type") for e in received]
    assert "step" in types
    assert types[-1] == "done"

    steps = (await db_session.run_sync(
        lambda sync: sync.query(AgentRunStep).filter_by(run_id=run.id).order_by(AgentRunStep.index).all()
    ))
    assert run.status == "completed"
    assert len(steps) >= 1
    assert any(s.tool == "clarify_requirement" for s in steps)


@pytest.mark.asyncio
async def test_slice_approval_gate_on_open_pr(db_session, seed_user, seed_project):
    """open_pr requires_approval=True -> raises ApprovalRequired, does NOT execute."""
    from app.ai.agents.runtime import ApprovalRequired
    from app.ai.agents.tools import get_tool

    tool = get_tool("open_pr")
    assert tool is not None, "open_pr tool must be registered"
    assert tool.requires_approval is True

    script = [
        _react(tool="read_file", arguments={"path": "README.md"}),
        _react(tool="open_pr", arguments={"title": "t", "body": "b"}),
    ]
    provider = ScriptedProvider(script)
    from app.ai.service import AIService
    svc = AIService(provider=provider, db=db_session, current_user=seed_user)
    runtime = AgentRuntime(provider, service=svc, max_steps=8)

    saw_approval = False
    with pytest.raises(ApprovalRequired):
        async for event in runtime.run_events(goal="提 PR"):
            if event.get("type") == "approval_required":
                saw_approval = True
                assert event["tool"] == "open_pr"
    assert saw_approval


@pytest.mark.asyncio
async def test_slice_drive_coding_agent_runs_without_approval(db_session, seed_user, seed_project):
    """drive_coding_agent is mutating but requires_approval=False -> executes in-loop."""
    from app.ai.agents.runtime import ApprovalRequired
    from app.ai.agents.tools import get_tool

    tool = get_tool("drive_coding_agent")
    assert tool is not None
    assert tool.mutating is True
    assert tool.requires_approval is False

    script = [
        _react(tool="drive_coding_agent", arguments={"task": "add README"}),
        _react(final=True, answer="完成"),
    ]
    provider = ScriptedProvider(script)
    from app.ai.service import AIService
    svc = AIService(provider=provider, db=db_session, current_user=seed_user)
    runtime = AgentRuntime(provider, service=svc, max_steps=8)

    approval_raised = False
    final_answer = ""
    try:
        async for event in runtime.run_events(goal="加 README"):
            if event.get("type") == "approval_required":
                approval_raised = True
            if event.get("type") == "step" and event.get("final"):
                final_answer = event["step"].observation or ""
    except ApprovalRequired:
        approval_raised = True

    assert not approval_raised, "drive_coding_agent must NOT trigger approval"
    assert final_answer == "完成"


@pytest_asyncio.fixture
async def http_app(db_session, seed_user):
    from app.core.database import get_db
    from app.core.deps import get_current_user

    async def override_db():
        yield db_session

    async def override_user():
        return seed_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    yield app
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_slice_http_get_returns_run_and_steps(http_app, db_session, seed_user, seed_project):
    """GET /runs/{id} returns the persisted run + steps to the frontend."""
    from app.models.agent_run import AgentRun, AgentRunStatus as ModelStatus
    from datetime import datetime, timezone

    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="测试目标",
        status=ModelStatus.completed.value,
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
        step_count=1,
        answer="完成",
    )
    db_session.add(run)
    await db_session.flush()
    db_session.add(AgentRunStep(
        run_id=run.id, index=0, thought="t", tool="clarify_requirement",
        arguments_json="{}", observation="ok",
    ))
    await db_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(f"/api/v1/ai/agents/runs/{run.id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert body["goal"] == "测试目标"
        assert len(body["steps"]) == 1
        assert body["steps"][0]["tool"] == "clarify_requirement"


# ---------------------------------------------------------------------------
# ADR-0002 resume / failure / concurrency tests
# ---------------------------------------------------------------------------



class _TestSessionCM:
    """Async context manager yielding the test fixture's session."""
    def __init__(self, session):
        self._session = session
    async def __aenter__(self):
        return self._session
    async def __aexit__(self, *exc):
        return False


def _patch_session(monkeypatch, db_session):
    import app.core.database as dbmod
    monkeypatch.setattr(dbmod, "async_session", lambda: _TestSessionCM(db_session))


@pytest.mark.asyncio
async def test_resume_completes_run_when_open_pr_succeeds(db_session, seed_user, seed_project, monkeypatch):
    _patch_session(monkeypatch, db_session)
    """ADR-0002 decision 1/2: on approval, resume re-executes ONLY open_pr
    against the persisted workspace_path, appends a step, sets run completed.
    The LLM/runtime is NOT re-invoked."""
    from app.approvals.resume import resume_agent_run
    from app.models.agent_run import AgentRunStatus as ModelStatus
    from app.models.approval import ApprovalRequest, ApprovalStatus

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="g", status=ModelStatus.awaiting_approval.value,
        workspace_path="/tmp/persisted-ws",
        step_count=2,
    )
    db_session.add(run)
    await db_session.flush()
    approval = ApprovalRequest(
        project_id=seed_project.id, entity_type="custom", entity_id=run.id,
        title="t",
        description=(
            '工具: open_pr\n'
            '参数: {"project_id": "' + str(seed_project.id) + '", "title": "feat"}\n'
            '推理: go'
        ),
        payload_json=json.dumps({
            "tool": "open_pr",
            "arguments": {"project_id": str(seed_project.id), "title": "feat"},
        }),
        status=ApprovalStatus.approved.value, requester_id=seed_user.id,
    )
    approval.approver_id = seed_user.id
    approval.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db_session.add(approval)
    await db_session.flush()
    run.approval_request_id = approval.id
    await _attach_approval_manifest(db_session, run, approval, monkeypatch)
    await db_session.commit()

    # Stub open_pr so resume does not touch the filesystem. The stub records
    # that it was invoked with the persisted workspace_path pre-seeded.
    invoked = {}

    class _StubTool:
        requires_approval = True
        mutating = True
        name = "open_pr"
        async def run(self, svc, args):
            from app.ai.agents.code_tools import _WORKSPACE_ATTR
            cache = getattr(svc, _WORKSPACE_ATTR, {})
            invoked["workspace"] = str(cache.get(("ws", args["project_id"]), "<missing>"))
            invoked["args"] = args
            return '{"pr": "branch-created"}'

    import app.approvals.resume as resume_mod
    monkeypatch.setattr(resume_mod, "get_tool", lambda name: _StubTool())

    await resume_agent_run(
        run_id=run.id, approval_id=approval.id, user_id=seed_user.id,
    )
    await db_session.refresh(run)

    assert run.status == ModelStatus.completed.value
    assert run.finished_at is not None
    # open_pr was called with the persisted workspace_path, not a fresh clone.
    assert invoked.get("workspace") == "/tmp/persisted-ws"
    # A new step was appended (step_count went 2 -> 3).
    assert run.step_count == 3


@pytest.mark.asyncio
async def test_resume_prefers_structured_payload_over_text(db_session, seed_user, seed_project, monkeypatch):
    _patch_session(monkeypatch, db_session)
    """Resume reads the paused open_pr arguments from payload_json (structured)
    when present, and only falls back to parsing the description text when the
    payload is absent. Guards against the fragile text parser being the only
    source of truth for the resumed tool arguments."""
    from app.approvals.resume import resume_agent_run
    from app.models.agent_run import AgentRunStatus as ModelStatus
    from app.models.approval import ApprovalRequest, ApprovalStatus

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="g", status=ModelStatus.awaiting_approval.value,
        workspace_path="/tmp/persisted-ws-2",
        step_count=1,
    )
    db_session.add(run)
    await db_session.flush()

    payload_args = {"project_id": str(seed_project.id), "title": "from-payload"}
    approval = ApprovalRequest(
        project_id=seed_project.id, entity_type="custom", entity_id=run.id,
        title="t",
        # Deliberately WRONG args in the description text — if resume used this
        # instead of the structured payload, the test would see title=from-text.
        description=(
            '工具: open_pr\n'
            '参数: {"project_id": "' + str(seed_project.id) + '", "title": "from-text"}\n'
            '推理: go'
        ),
        payload_json=json.dumps({
            "tool": "open_pr",
            "arguments": payload_args,
            "thought": "go",
        }),
        status=ApprovalStatus.approved.value, requester_id=seed_user.id,
    )
    approval.approver_id = seed_user.id
    approval.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db_session.add(approval)
    await db_session.flush()
    run.approval_request_id = approval.id
    await _attach_approval_manifest(db_session, run, approval, monkeypatch)
    await db_session.commit()

    captured = {}

    class _StubTool:
        requires_approval = True
        mutating = True
        name = "open_pr"
        async def run(self, svc, args):
            captured["args"] = args
            return '{"pr": "ok"}'

    import app.approvals.resume as resume_mod
    monkeypatch.setattr(resume_mod, "get_tool", lambda name: _StubTool())

    await resume_agent_run(
        run_id=run.id, approval_id=approval.id, user_id=seed_user.id,
    )
    await db_session.refresh(run)

    assert run.status == ModelStatus.completed.value
    # The structured payload won over the description text.
    assert captured.get("args", {}).get("title") == "from-payload"


@pytest.mark.asyncio
async def test_resume_failure_sets_error_code(db_session, seed_user, seed_project, monkeypatch):
    _patch_session(monkeypatch, db_session)
    """If open_pr throws during resume, run -> failed + error_code set,
    approval stays approved (ADR-0002 decision 5)."""
    from app.approvals.resume import resume_agent_run
    from app.models.agent_run import AgentRunStatus as ModelStatus
    from app.models.approval import ApprovalRequest, ApprovalStatus

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="g", status=ModelStatus.awaiting_approval.value,
        workspace_path="/nonexistent/path/no-such-dir",
    )
    db_session.add(run)
    await db_session.flush()
    approval = ApprovalRequest(
        project_id=seed_project.id, entity_type="custom", entity_id=run.id,
        title="t",
        description='工具: open_pr\n参数: {"project_id": "' + str(seed_project.id) + '", "title": "t"}\n推理: x',
        status=ApprovalStatus.approved.value, requester_id=seed_user.id,
    )
    approval.approver_id = seed_user.id
    approval.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db_session.add(approval)
    await db_session.flush()
    run.approval_request_id = approval.id
    await db_session.commit()

    await resume_agent_run(
        run_id=run.id, approval_id=approval.id, user_id=seed_user.id,
    )
    await db_session.refresh(run)
    await db_session.refresh(approval)
    assert run.status == ModelStatus.failed.value
    assert run.error_code is not None
    # Approval stays approved (authorization is irreversible intent).
    assert approval.status == ApprovalStatus.approved.value


@pytest.mark.asyncio
async def test_decide_approval_optimistic_lock_dedupes(db_session, seed_user, seed_project):
    """Two concurrent decide_approval calls: only one flips pending -> approved,
    the other sees the already-decided row. ADR-0002 Q7."""
    from app.approvals.service import ApprovalService
    from app.approvals.schemas import ApprovalDecision
    from app.models.approval import ApprovalRequest, ApprovalStatus

    approval = ApprovalRequest(
        project_id=seed_project.id, entity_type="custom", entity_id=None,
        title="t", status=ApprovalStatus.pending.value, requester_id=seed_user.id,
    )
    db_session.add(approval)
    await db_session.commit()

    svc = ApprovalService(db_session)
    # First decide wins.
    await svc.decide_approval(
        approval.id,
        ApprovalDecision(status=ApprovalStatus.approved, decision_notes="first"),
        seed_user,
    )
    await db_session.refresh(approval)
    assert approval.status == ApprovalStatus.approved.value
    notes_after_first = approval.decision_notes

    # Second decide on the same approval (now already approved) is a no-op:
    # the WHERE status='pending' clause won't match, so the row is untouched.
    await svc.decide_approval(
        approval.id,
        ApprovalDecision(status=ApprovalStatus.rejected, decision_notes="second"),
        seed_user,
    )
    await db_session.refresh(approval)
    # Status stayed approved (the optimistic lock refused the second flip).
    assert approval.status == ApprovalStatus.approved.value
    assert approval.decision_notes == notes_after_first


@pytest.mark.asyncio
async def test_sweeper_auto_rejects_stale_pending(db_session, seed_user, seed_project, tmp_path, monkeypatch):
    """Runs awaiting approval past the TTL window are auto-rejected + failed."""
    from datetime import datetime, timezone, timedelta
    from app.scheduler.workspace_sweeper import sweep_workspaces
    from app.models.agent_run import AgentRunStatus as ModelStatus
    from app.models.approval import ApprovalRequest, ApprovalStatus
    from app.core.config import get_settings

    # Force a 0h approval window so the run is immediately stale.
    monkeypatch.setattr(
        get_settings().code_agent, "approval_window_hours", 0
    )
    monkeypatch.setattr(
        get_settings().code_agent, "terminal_observation_window_hours", 0
    )

    ws = tmp_path / "run-stale"
    ws.mkdir()

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id, goal="g",
        status=ModelStatus.awaiting_approval.value, workspace_path=str(ws),
        # created_at defaults to now; back-date it so it's past the 0h window.
    )
    # Back-date created_at so the run is stale.
    run.created_at = datetime.now(timezone.utc) - timedelta(hours=2)
    db_session.add(run)
    await db_session.flush()
    approval = ApprovalRequest(
        project_id=seed_project.id, entity_type="custom", entity_id=run.id,
        title="t", status=ApprovalStatus.pending.value, requester_id=seed_user.id,
    )
    db_session.add(approval)
    await db_session.flush()
    run.approval_request_id = approval.id
    await db_session.commit()

    # Point workspace_root at tmp_path so the sweeper can delete inside it.
    monkeypatch.setattr(
        get_settings().code_agent, "workspace_root", str(tmp_path)
    )

    _patch_session(monkeypatch, db_session)
    await sweep_workspaces()
    await db_session.refresh(run)
    await db_session.refresh(approval)
    assert run.status == ModelStatus.failed.value
    assert approval.status == ApprovalStatus.rejected.value
    assert not ws.exists(), "workspace dir should be removed"

@pytest.mark.asyncio
async def test_resume_emits_resumed_event_and_audit_log(db_session, seed_user, seed_project, monkeypatch):
    """ADR-0002 hardening: resume broadcasts a `resumed` SSE event (so the UI
    can transition awaiting_approval -> running -> completed) and writes an
    `agent.run.resume` audit log entry."""
    from app.approvals.resume import resume_agent_run
    from app.models.agent_run import AgentRunStatus as ModelStatus
    from app.models.approval import ApprovalRequest, ApprovalStatus
    from app.models.audit_log import AuditLog
    from app.events.service import event_service

    _patch_session(monkeypatch, db_session)

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id, goal="g",
        status=ModelStatus.awaiting_approval.value, workspace_path="/tmp/ws",
        step_count=1,
    )
    db_session.add(run)
    await db_session.flush()
    approval = ApprovalRequest(
        project_id=seed_project.id, entity_type="custom", entity_id=run.id,
        title="t",
        description=(
            '工具: open_pr\n'
            '参数: {"project_id": "' + str(seed_project.id) + '", "title": "feat"}\n'
            '推理: go'
        ),
        payload_json=json.dumps({
            "tool": "open_pr",
            "arguments": {"project_id": str(seed_project.id), "title": "feat"},
        }),
        status=ApprovalStatus.approved.value, requester_id=seed_user.id,
    )
    approval.approver_id = seed_user.id
    approval.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db_session.add(approval)
    await db_session.flush()
    run.approval_request_id = approval.id
    await _attach_approval_manifest(db_session, run, approval, monkeypatch)
    await db_session.commit()

    # Capture SSE events on the run's channel.
    received = []

    async def collect(ch):
        async for ev in event_service.subscribe(ch):
            received.append(ev)
            if ev.get("type") == "done":
                break

    import asyncio
    collector = asyncio.create_task(collect(str(run.id)))
    # Let the collector register its queue before resume broadcasts.
    await asyncio.sleep(0)

    class _StubTool:
        requires_approval = True
        name = "open_pr"
        async def run(self, svc, args):
            return '{"pr": "ok"}'

    import app.approvals.resume as resume_mod
    monkeypatch.setattr(resume_mod, "get_tool", lambda name: _StubTool())

    await resume_agent_run(
        run_id=run.id, approval_id=approval.id, user_id=seed_user.id,
    )
    await db_session.refresh(run)

    # The `resumed` event was broadcast before open_pr executed.
    types = [e.get("type") for e in received]
    assert "resumed" in types, f"expected 'resumed' event in {types}"

    # Audit log entry was written.
    from sqlalchemy import select
    audit_rows = (await db_session.execute(
        select(AuditLog).where(
            AuditLog.entity_type == "agent_run",
            AuditLog.entity_id == str(run.id),
            AuditLog.action == "agent.run.resume",
        )
    )).scalars().all()
    assert len(audit_rows) == 1
    assert audit_rows[0].changes is not None

    # Avoid a hanging collector task.
    try:
        await asyncio.wait_for(collector, timeout=2)
    except asyncio.TimeoutError:
        collector.cancel()

@pytest.mark.asyncio
async def test_approval_carries_structured_diff_payload(db_session, seed_user, seed_project, monkeypatch):
    """When the agent pauses at open_pr, the resulting ApprovalRequest carries
    a payload_json with the sandbox diff + changed_files so the Approvals UI
    can render the code changes the reviewer is approving."""
    from pathlib import Path
    from app.ai.agents.code_tools import _WORKSPACE_ATTR
    from app.ai.service import AIService
    from app.models.approval import ApprovalRequest

    # Create a real throwaway git workspace so _git status/diff works.
    import asyncio, tempfile
    ws = Path(tempfile.mkdtemp(prefix="rdtools-payload-test-"))
    proc = await asyncio.create_subprocess_exec(
        "git", "init", "-q", str(ws),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    await proc.communicate()
    # Configure a dummy commit so HEAD exists.
    (ws / "README.md").write_text("# test\n")
    proc = await asyncio.create_subprocess_exec(
        "git", "-C", str(ws), "add", "-A",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    await proc.communicate()
    proc = await asyncio.create_subprocess_exec(
        "git", "-C", str(ws), "-c", "user.email=t@t", "-c", "user.name=t",
        "commit", "-q", "-m", "init",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    await proc.communicate()
    # Make a change so there's a diff to capture.
    (ws / "feature.py").write_text("print('hi')\n")

    # Drive a run that hits open_pr's approval gate.
    script = [
        _react(tool="open_pr", arguments={
            "project_id": str(seed_project.id),
            "title": "feat: add thing",
            "body": "body text",
        }),
    ]
    provider = ScriptedProvider(script)
    svc = AIService(provider=provider, db=db_session, current_user=seed_user)
    # Pre-seed the workspace cache so _drive_existing_run picks it up.
    setattr(svc, _WORKSPACE_ATTR, {("ws", str(seed_project.id)): ws})

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="提 PR", status=ModelStatus_running(),
    )
    db_session.add(run)
    await db_session.flush()

    # Patch the workspace resolver so the runtime uses our pre-made workspace
    # (with uncommitted changes) instead of cloning.
    import app.ai.agents.code_tools as code_tools_mod
    async def _fake_resolve(svc, project_id):
        return ws
    original_resolve = code_tools_mod._resolve_project_workspace
    code_tools_mod._resolve_project_workspace = _fake_resolve

    original_get = svc_mod._get_provider
    svc_mod._get_provider = lambda: provider
    try:
        service = AgentService(db_session)
        # Inject the pre-seeded cache onto the service _drive_existing_run builds.
        await service._drive_existing_run(
            run_id=run.id, user=seed_user, goal="提 PR",
            project_id=seed_project.id, context=None, max_steps=4,
        )
    finally:
        svc_mod._get_provider = original_get
        code_tools_mod._resolve_project_workspace = original_resolve
    await db_session.commit()

    await db_session.refresh(run)
    assert run.status == "awaiting_approval"
    approval = await db_session.get(ApprovalRequest, run.approval_request_id)
    assert approval is not None
    assert approval.payload_json is not None, "payload must be captured for agent approvals"
    payload = json.loads(approval.payload_json)
    assert payload["tool"] == "open_pr"
    assert "changed_files" in payload
    assert any("feature.py" in f for f in payload["changed_files"]), payload["changed_files"]
    assert "diff" in payload and payload["diff"], "diff must be non-empty"

    # Cleanup.
    import shutil
    shutil.rmtree(ws, ignore_errors=True)


def ModelStatus_running():
    from app.models.agent_run import AgentRunStatus as MS
    return MS.running




@pytest.mark.asyncio
async def test_open_pr_injects_review_findings_into_approval(db_session, seed_user, seed_project, monkeypatch):
    """ADR-0001 Branch F (Q3a, p2): when open_pr hits the approval gate, the
    runtime auto-runs review_diff and attaches the Findings to the
    ApprovalRequired extra_payload. The business agent never schedules review;
    it is injected by the gate."""
    from app.ai.agents.runtime import ApprovalRequired
    from app.ai.agents.findings import Finding

    # Stub run_independent_review so we don't need a real workspace/LLM.
    injected_findings = [
        Finding(severity="error", file="bug.py", line=10,
                description="null deref", action="ask-user"),
        Finding(severity="info", file="note.py", line=0,
                description="style nit", action="no-op"),
    ]
    async def _fake_review(svc, *, project_id, title, body):
        from app.ai.agents.review_diff import ReviewOutcome

        return ReviewOutcome(
            injected_findings,
            review_status="completed",
            coverage_status="complete",
            snapshot_id="snapshot:test",
            covered_files=["bug.py", "note.py"],
            omitted_files=[],
        )
    monkeypatch.setattr(
        "app.ai.agents.review_diff.run_independent_review", _fake_review,
    )

    script = [
        _react(tool="open_pr", arguments={
            "project_id": str(seed_project.id),
            "title": "feat: x",
            "body": "b",
        }),
    ]
    provider = ScriptedProvider(script)
    from app.ai.service import AIService
    svc = AIService(provider=provider, db=db_session, current_user=seed_user)
    runtime = AgentRuntime(provider, service=svc, max_steps=4)

    caught_exc = None
    try:
        async for _event in runtime.run_events(goal="提 PR"):
            pass
    except ApprovalRequired as exc:
        caught_exc = exc

    assert caught_exc is not None, "open_pr must raise ApprovalRequired"
    assert caught_exc.tool.name == "open_pr"
    # The injected findings are on extra_payload.
    findings = caught_exc.extra_payload.get("findings", [])
    assert len(findings) == 2, f"expected 2 findings, got {findings}"
    assert findings[0]["severity"] == "error"
    assert findings[0]["file"] == "bug.py"
    # auto_approvable is False because one finding has action != no-op.
    assert caught_exc.extra_payload["auto_approvable"] is False


@pytest.mark.asyncio
async def test_open_pr_auto_approvable_when_all_noop(db_session, seed_user, seed_project, monkeypatch):
    """When all findings are action=no-op, auto_approvable is True (advisory
    signal — human still approves, Q3b decision c1)."""
    from app.ai.agents.runtime import ApprovalRequired
    from app.ai.agents.findings import Finding
    from app.ai.agents.review_diff import ReviewOutcome
    injected = [
        Finding(severity="info", file="x.py", line=0,
                description="looks fine", action="no-op"),
    ]
    async def _fake_review(svc, *, project_id, title, body):
        return ReviewOutcome(
            injected,
            review_status="completed",
            coverage_status="complete",
            snapshot_id="snapshot:test",
            covered_files=["x.py"],
            omitted_files=[],
        )
    monkeypatch.setattr(
        "app.ai.agents.review_diff.run_independent_review", _fake_review,
    )

    script = [
        _react(tool="open_pr", arguments={
            "project_id": str(seed_project.id),
            "title": "feat: y",
        }),
    ]
    provider = ScriptedProvider(script)
    from app.ai.service import AIService
    svc = AIService(provider=provider, db=db_session, current_user=seed_user)
    runtime = AgentRuntime(provider, service=svc, max_steps=4)

    caught = None
    try:
        async for _event in runtime.run_events(goal="提 PR"):
            pass
    except ApprovalRequired as exc:
        caught = exc

    assert caught is not None
    assert caught.extra_payload["auto_approvable"] is True
    assert len(caught.extra_payload["findings"]) == 1


@pytest.mark.asyncio
async def test_service_persists_findings_in_payload_json(db_session, seed_user, seed_project, monkeypatch):
    """The full _drive_existing_run path: findings from the injected review
    end up in ApprovalRequest.payload_json, merged with the diff payload."""
    import app.ai.agents.service as svc_mod
    from app.ai.agents.findings import Finding

    # Stub run_independent_review.
    async def _fake_review(svc, *, project_id, title, body):
        from app.ai.agents.review_diff import ReviewOutcome

        return ReviewOutcome(
            [Finding(severity="warning", file="w.py", line=5,
                     description="check this", action="ask-user")],
            review_status="completed",
            coverage_status="complete",
            snapshot_id="snapshot:test",
            covered_files=["w.py"],
            omitted_files=[],
        )
    monkeypatch.setattr(
        "app.ai.agents.review_diff.run_independent_review", _fake_review,
    )

    # Stub the workspace resolver so we don't clone.
    import app.ai.agents.code_tools as code_tools_mod
    import tempfile
    from pathlib import Path
    ws = Path(tempfile.mkdtemp(prefix="rdtools-review-test-"))
    init = await asyncio.create_subprocess_exec("git", "init", "-q", str(ws))
    assert await init.wait() == 0
    async def _fake_resolve(svc, project_id):
        return ws
    monkeypatch.setattr(code_tools_mod, "_resolve_project_workspace", _fake_resolve)

    script = [
        _react(tool="open_pr", arguments={
            "project_id": str(seed_project.id),
            "title": "feat: z",
            "body": "body",
        }),
    ]
    provider = ScriptedProvider(script)
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="g", status=ModelStatus_running(),
    )
    db_session.add(run)
    await db_session.flush()

    from app.ai.agents.service import AgentService
    service = AgentService(db_session)
    await service._drive_existing_run(
        run_id=run.id, user=seed_user, goal="g",
        project_id=seed_project.id, context=None, max_steps=4,
    )
    await db_session.commit()

    await db_session.refresh(run)
    assert run.status == "awaiting_approval"
    from app.models.approval import ApprovalRequest
    approval = await db_session.get(ApprovalRequest, run.approval_request_id)
    assert approval is not None
    payload = json.loads(approval.payload_json)
    assert "findings" in payload, f"findings missing from payload: {payload}"
    assert len(payload["findings"]) == 1
    assert payload["findings"][0]["file"] == "w.py"
    assert payload["auto_approvable"] is False



@pytest.mark.asyncio
async def test_run_response_exposes_error_code(db_session, seed_user, seed_project):
    """AgentRunResponse schema surfaces error_code so the frontend can show
    differentiated guidance (ADR-0002 decision 4; error_code frontend UX)."""
    from app.ai.agents.schemas import AgentRunResponse

    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id,
        goal="g", status="failed", error_code="provider_auth",
        answer="AI 服务认证失败",
    )
    db_session.add(run)
    await db_session.commit()
    # Build the schema from explicit fields (the steps relationship would
    # need an async load; we only care that error_code flows through).
    resp = AgentRunResponse(
        id=run.id, project_id=run.project_id, goal=run.goal,
        status=run.status, answer=run.answer, error_code=run.error_code,
        step_count=0, created_at=run.created_at, steps=[],
    )
    assert resp.error_code == "provider_auth"
    assert resp.status == "failed"
