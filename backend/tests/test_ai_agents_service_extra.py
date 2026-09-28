"""Extra tests for ``app.ai.agents.service`` (orchestration + persistence).

Drives ``AgentService.start_run`` / ``start_run_background`` /
``_drive_existing_run`` with scripted providers. All provider access goes
through a monkeypatched ``_get_provider``; git + workspace resolution are
patched in ``app.ai.agents.code_tools``. No network, no subprocesses.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest
import pytest_asyncio

import app.ai.agents.code_tools as code_tools_mod
import app.ai.agents.service as svc_mod
import app.core.database as dbmod
from app.ai.agents.runtime import AgentStep
from app.ai.agents.service import AgentService, _event_payload
from app.ai.providers.base import AIProvider
from app.events.service import event_service
from app.models.agent_run import AgentRun, AgentRunStep
from app.models.agent_run import AgentRunStatus as ModelStatus
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.audit_log import AuditLog
from sqlalchemy import select


class _ScriptedProvider(AIProvider):
    def __init__(self, script):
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

    async def stream_completion(self, messages, **kwargs):
        yield ""


class _ExplodingProvider(AIProvider):
    def __init__(self, message: str):
        self._message = message

    async def chat_completion(self, messages, **kwargs) -> str:
        raise RuntimeError(self._message)

    async def stream_completion(self, messages, **kwargs):
        yield ""


class _AuthFailProvider(AIProvider):
    async def chat_completion(self, messages, **kwargs) -> str:
        raise Exception("Error code: 401 - invalid api key")

    async def stream_completion(self, messages, **kwargs):
        yield ""


def _react(*, tool=None, arguments=None, thought="t", final=False, answer=None) -> str:
    action = {"tool": tool, "arguments": arguments or {}} if tool else None
    payload = {"thought": thought, "action": action, "final": final}
    if answer is not None:
        payload["answer"] = answer
    return json.dumps(payload)


class _SessionCM:
    """Async context manager reusing the fixture session for background work."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


async def _drain_tasks(timeout: float = 5.0) -> None:
    """Await every pending task (e.g. start_run_background's _bg) to finish."""
    current = asyncio.current_task()
    pending = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
    if pending:
        await asyncio.wait_for(asyncio.gather(*pending), timeout=timeout)


async def _collect_until_done(channel: str) -> asyncio.Task:
    received: list[dict] = []

    async def _collect():
        async for ev in event_service.subscribe(channel):
            received.append(ev)
            if ev.get("type") in {"done", "error"}:
                break

    task = asyncio.create_task(_collect())
    await asyncio.sleep(0.01)  # let the subscriber queue register
    task.received = received  # type: ignore[attr-defined]
    return task


@pytest_asyncio.fixture
async def run_row(db_session, seed_user, seed_project) -> AgentRun:
    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="目标",
        status=ModelStatus.running.value,
    )
    db_session.add(run)
    await db_session.flush()
    return run


# ---------------------------------------------------------------------------
# _event_payload
# ---------------------------------------------------------------------------


def test_event_payload_step_event_truncates_observation():
    step = AgentStep(
        index=2, thought="th", tool="read_file", arguments={"p": 1},
        observation="x" * 5000, error=None,
    )
    payload = _event_payload({"type": "step", "step": step, "final": True})
    assert payload["type"] == "step"
    assert payload["final"] is True
    assert payload["step"]["index"] == 2
    assert payload["step"]["tool"] == "read_file"
    assert len(payload["step"]["observation"]) == 4000


def test_event_payload_approval_required_without_step():
    payload = _event_payload(
        {"type": "approval_required", "tool": "open_pr", "arguments": {"a": 1}}
    )
    assert payload == {
        "type": "approval_required", "tool": "open_pr", "arguments": {"a": 1},
    }


def test_event_payload_plain_event():
    assert _event_payload({"type": "done"}) == {"type": "done"}
    assert _event_payload({}) == {"type": None}


# ---------------------------------------------------------------------------
# start_run (blocking path)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_start_run_completed(db_session, seed_user, seed_project, monkeypatch):
    provider = _ScriptedProvider([_react(final=True, answer="分析完毕")])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    service = AgentService(db_session)
    run = await service.start_run(
        user=seed_user, goal="分析需求", project_id=seed_project.id,
        context="背景", max_steps=4,
    )
    await db_session.commit()

    assert run.status == ModelStatus.completed.value
    assert run.answer == "分析完毕"
    assert run.finished_at is not None
    assert run.step_count == 1

    steps = (await db_session.execute(
        select(AgentRunStep).where(AgentRunStep.run_id == run.id)
    )).scalars().all()
    assert len(steps) == 1
    assert steps[0].observation == "分析完毕"

    # Both start + finish audit entries were written.
    audit = (await db_session.execute(
        select(AuditLog).where(
            AuditLog.entity_type == "agent_run",
            AuditLog.entity_id == str(run.id),
        )
    )).scalars().all()
    assert {a.action for a in audit} == {"agent.run.start", "agent.run.finish"}


@pytest.mark.asyncio
async def test_start_run_budget_exhausted(db_session, seed_user, monkeypatch):
    provider = _ScriptedProvider([
        _react(tool="read_file", arguments={}),  # KeyError -> tool error step
        _react(tool="read_file", arguments={}),
    ])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    service = AgentService(db_session)
    run = await service.start_run(user=seed_user, goal="g", max_steps=2)
    assert run.status == ModelStatus.failed.value
    assert run.answer == "达到最大步数仍未完成。"
    assert run.step_count == 2
    assert run.finished_at is not None


@pytest.mark.asyncio
async def test_start_run_approval_required(db_session, seed_user, seed_project, monkeypatch):
    provider = _ScriptedProvider([
        _react(tool="create_work_item", arguments={
            "title": "新工作项", "project_id": str(seed_project.id),
        }),
    ])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    service = AgentService(db_session)
    run = await service.start_run(
        user=seed_user, goal="创建工作项", project_id=seed_project.id, max_steps=4,
    )
    await db_session.commit()

    assert run.status == ModelStatus.awaiting_approval.value
    assert run.approval_request_id is not None
    assert run.finished_at is not None  # blocking path always finishes
    assert str(run.approval_request_id) in (run.answer or "")

    approval = await db_session.get(ApprovalRequest, run.approval_request_id)
    assert approval is not None
    assert approval.status == ApprovalStatus.pending.value
    assert "create_work_item" in approval.title
    assert approval.requester_id == seed_user.id
    assert approval.project_id == seed_project.id


@pytest.mark.asyncio
async def test_start_run_generic_exception_marks_failed(
    db_session, seed_user, monkeypatch
):
    monkeypatch.setattr(
        svc_mod, "_get_provider", lambda: _ExplodingProvider("boom")
    )
    service = AgentService(db_session)
    run = await service.start_run(user=seed_user, goal="g", max_steps=2)
    assert run.status == ModelStatus.failed.value
    assert "Agent 执行失败" in (run.answer or "")
    assert "RuntimeError" in (run.answer or "")
    assert "boom" not in (run.answer or "")
    assert run.finished_at is not None


# ---------------------------------------------------------------------------
# start_run_background
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_start_run_background_completes(
    db_session, seed_user, seed_project, monkeypatch
):
    provider = _ScriptedProvider([_react(final=True, answer="后台完成")])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)
    monkeypatch.setattr(dbmod, "async_session", lambda: _SessionCM(db_session))

    service = AgentService(db_session)
    run = await service.start_run_background(
        user=seed_user, goal="后台任务", project_id=seed_project.id, max_steps=3,
    )
    assert run.status == ModelStatus.running.value
    run_id = run.id

    await _drain_tasks()

    row = await db_session.get(AgentRun, run_id)
    assert row is not None
    assert row.status == ModelStatus.completed.value
    assert row.answer == "后台完成"
    assert row.finished_at is not None
    assert row.step_count == 1


# ---------------------------------------------------------------------------
# _drive_existing_run
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_drive_existing_run_missing_row_returns_none(db_session, seed_user):
    service = AgentService(db_session)
    result = await service._drive_existing_run(
        run_id=uuid.uuid4(), user=seed_user, goal="g",
        project_id=None, context=None, max_steps=1,
    )
    assert result is None


@pytest.mark.asyncio
async def test_drive_existing_run_completed(
    db_session, seed_user, seed_project, run_row, monkeypatch
):
    provider = _ScriptedProvider([_react(final=True, answer="直接完成")])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    service = AgentService(db_session)
    result = await service._drive_existing_run(
        run_id=run_row.id, user=seed_user, goal="g",
        project_id=seed_project.id, context=None, max_steps=3,
    )
    assert result.status == ModelStatus.completed.value
    assert result.answer == "直接完成"
    assert result.finished_at is not None


@pytest.mark.asyncio
async def test_drive_existing_run_budget_exhausted(
    db_session, seed_user, run_row, monkeypatch
):
    provider = _ScriptedProvider([
        _react(tool="read_file", arguments={}),
    ])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    service = AgentService(db_session)
    result = await service._drive_existing_run(
        run_id=run_row.id, user=seed_user, goal="g",
        project_id=None, context=None, max_steps=1,
    )
    assert result.status == ModelStatus.failed.value
    assert result.answer == "达到最大步数仍未完成。"
    assert result.finished_at is not None


def _git_fake(monkeypatch, calls, diff="cached-diff"):
    async def _fake_git(args, cwd):
        calls.append((tuple(args), cwd))
        if args[:1] == ["status"]:
            return 0, " M app.py\n\n?? new.py\n", ""
        if args[:1] == ["add"]:
            return 0, "", ""
        if args[:1] == ["diff"]:
            return 0, diff, ""
        return 0, "", ""

    monkeypatch.setattr(code_tools_mod, "_git", _fake_git)


def _findings_stub(monkeypatch, findings):
    from app.ai.agents.review_diff import ReviewOutcome

    async def _fake_review(svc, *, project_id, title, body):
        return ReviewOutcome(
            findings,
            review_status="completed",
            coverage_status="complete",
            snapshot_id="snapshot:test",
            covered_files=[],
            omitted_files=[],
        )

    monkeypatch.setattr(
        "app.ai.agents.review_diff.run_independent_review", _fake_review
    )


@pytest.mark.asyncio
async def test_drive_approval_with_cached_workspace(
    db_session, seed_user, seed_project, run_row, monkeypatch
):
    """Approval handler reads the workspace from the AIService cache, captures
    status/diff via git, and merges review findings into the payload."""
    from app.ai.agents.findings import Finding
    from app.ai.service import AIService as RealAIService

    async def _tree_digest(_workspace_path):
        return "test-tree-digest"

    monkeypatch.setattr("app.approvals.manifest.workspace_tree_digest", _tree_digest)

    findings = [
        Finding(severity="error", file="f.py", line=3,
                description="有问题", action="ask-user"),
    ]
    _findings_stub(monkeypatch, findings)

    def _factory(**kwargs):
        inst = RealAIService(**kwargs)
        setattr(inst, code_tools_mod._WORKSPACE_ATTR,
                {("ws", str(seed_project.id)): Path("/tmp/cached-ws")})
        return inst

    monkeypatch.setattr(svc_mod, "AIService", _factory)

    calls: list = []
    _git_fake(monkeypatch, calls, diff="cached-diff\npassword=private-diff-value")
    turn = _react(tool="open_pr", arguments={
        "project_id": str(seed_project.id), "title": "feat: 改动", "body": "说明",
    }, thought="准备提 PR")
    provider = _ScriptedProvider([turn])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    collector = await _collect_until_done(str(run_row.id))

    service = AgentService(db_session)
    await service._drive_existing_run(
        run_id=run_row.id, user=seed_user, goal="提 PR",
        project_id=seed_project.id, context=None, max_steps=4,
    )
    await asyncio.wait_for(collector, timeout=5)

    await db_session.refresh(run_row)
    assert run_row.status == ModelStatus.awaiting_approval.value
    assert run_row.workspace_path == "/tmp/cached-ws"
    assert run_row.finished_at is None  # paused runs keep finished_at null

    approval = await db_session.get(ApprovalRequest, run_row.approval_request_id)
    assert approval is not None
    payload = json.loads(approval.payload_json)
    assert payload["tool"] == "open_pr"
    assert payload["changed_files"] == [" M app.py", "?? new.py"]
    assert payload["diff"] == "cached-diff\npassword=[REDACTED]"
    assert "thought" not in payload
    assert len(payload["findings"]) == 1
    assert payload["findings"][0]["file"] == "f.py"
    assert payload["auto_approvable"] is False
    assert approval.ai_review is None

    # Git was invoked against the cached workspace (status / add / diff).
    assert {c[0][0] for c in calls} == {"status", "add", "diff"}
    assert all(c[1] == "/tmp/cached-ws" for c in calls)

    # SSE stream saw approval_required + done.
    types = [e.get("type") for e in collector.received]  # type: ignore[attr-defined]
    assert "approval_required" in types
    assert types[-1] == "done"


@pytest.mark.asyncio
async def test_drive_approval_resolves_workspace_from_project_id(
    db_session, seed_user, seed_project, run_row, monkeypatch
):
    """No cache hit -> workspace resolved from the open_pr project_id arg."""
    _findings_stub(monkeypatch, [])
    resolved: list = []

    async def _tree_digest(_workspace_path):
        return "test-tree-digest"

    monkeypatch.setattr("app.approvals.manifest.workspace_tree_digest", _tree_digest)

    async def _resolve_ok(svc, project_id):
        resolved.append(project_id)
        return Path("/tmp/resolved-ws")

    monkeypatch.setattr(code_tools_mod, "_resolve_project_workspace", _resolve_ok)
    calls: list = []
    _git_fake(monkeypatch, calls)

    provider = _ScriptedProvider([_react(tool="open_pr", arguments={
        "project_id": str(seed_project.id), "title": "t",
    })])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    service = AgentService(db_session)
    await service._drive_existing_run(
        run_id=run_row.id, user=seed_user, goal="g",
        project_id=seed_project.id, context=None, max_steps=4,
    )
    await db_session.refresh(run_row)

    assert resolved == [str(seed_project.id)]
    assert run_row.status == ModelStatus.awaiting_approval.value
    assert run_row.workspace_path == "/tmp/resolved-ws"
    approval = await db_session.get(ApprovalRequest, run_row.approval_request_id)
    payload = json.loads(approval.payload_json)
    assert payload["diff"] == "cached-diff"
    # Empty findings list -> auto-approvable (advisory).
    assert payload["auto_approvable"] is True


@pytest.mark.asyncio
async def test_drive_approval_workspace_resolution_failure(
    db_session, seed_user, seed_project, run_row, monkeypatch
):
    """If workspace resolution fails, the approval is still created — just
    without a diff payload."""
    _findings_stub(monkeypatch, [])

    async def _resolve_boom(svc, project_id):
        raise RuntimeError("workspace unavailable")

    monkeypatch.setattr(code_tools_mod, "_resolve_project_workspace", _resolve_boom)

    provider = _ScriptedProvider([_react(tool="open_pr", arguments={
        "project_id": str(seed_project.id), "title": "t",
    })])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)

    service = AgentService(db_session)
    await service._drive_existing_run(
        run_id=run_row.id, user=seed_user, goal="g",
        project_id=seed_project.id, context=None, max_steps=4,
    )
    await db_session.refresh(run_row)

    assert run_row.status == ModelStatus.awaiting_approval.value
    assert run_row.workspace_path is None
    approval = await db_session.get(ApprovalRequest, run_row.approval_request_id)
    payload = json.loads(approval.payload_json)
    assert "diff" not in payload
    assert "changed_files" not in payload


@pytest.mark.asyncio
async def test_drive_existing_run_exception_classified_unknown(
    db_session, seed_user, run_row, monkeypatch
):
    monkeypatch.setattr(
        svc_mod, "_get_provider", lambda: _ExplodingProvider("boom")
    )
    collector = await _collect_until_done(str(run_row.id))

    service = AgentService(db_session)
    await service._drive_existing_run(
        run_id=run_row.id, user=seed_user, goal="g",
        project_id=None, context=None, max_steps=2,
    )
    await asyncio.wait_for(collector, timeout=5)
    await db_session.refresh(run_row)

    assert run_row.status == ModelStatus.failed.value
    assert run_row.error_code == "unknown"
    assert "boom" in (run_row.answer or "")
    assert run_row.finished_at is not None
    errors = [
        e for e in collector.received  # type: ignore[attr-defined]
        if e.get("type") == "error"
    ]
    assert len(errors) == 1
    assert errors[0]["error_code"] == "unknown"


@pytest.mark.asyncio
async def test_drive_existing_run_exception_classified_provider_auth(
    db_session, seed_user, run_row, monkeypatch
):
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: _AuthFailProvider())

    service = AgentService(db_session)
    await service._drive_existing_run(
        run_id=run_row.id, user=seed_user, goal="g",
        project_id=None, context=None, max_steps=2,
    )
    await db_session.refresh(run_row)
    assert run_row.status == ModelStatus.failed.value
    assert run_row.error_code == "provider_auth"
    assert "鉴权" in (run_row.answer or "")


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_run_and_list_runs_filters(db_session, seed_user, seed_project):
    run_project = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id, goal="with project",
        status=ModelStatus.completed.value,
    )
    run_bare = AgentRun(
        user_id=seed_user.id, goal="no project",
        status=ModelStatus.failed.value,
    )
    db_session.add_all([run_project, run_bare])
    await db_session.commit()

    service = AgentService(db_session)

    assert (await service.get_run(run_project.id)) is run_project
    assert await service.get_run(uuid.uuid4()) is None

    all_runs = await service.list_runs()
    assert {r.id for r in all_runs} == {run_project.id, run_bare.id}

    by_project = await service.list_runs(project_id=seed_project.id)
    assert [r.id for r in by_project] == [run_project.id]

    by_user = await service.list_runs(user_id=seed_user.id)
    assert len(by_user) == 2

    limited = await service.list_runs(limit=1)
    assert len(limited) == 1
