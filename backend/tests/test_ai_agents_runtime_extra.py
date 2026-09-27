"""Extra unit tests for ``app.ai.agents.runtime`` edge cases.

Covers the ``run()`` consumer, the no-tool nudge branch, unknown tools,
tool execution success/failure, step-budget exhaustion, context seeding,
and the ``_parse_action`` fallbacks — all with scripted providers and
monkeypatched workspace resolvers (no network, no subprocesses).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import pytest_asyncio

from app.ai.agents.runtime import (
    AgentRuntime,
    AgentRunStatus,
    AgentStep,
    ApprovalRequired,
)
from app.ai.providers.base import AIProvider
import app.ai.agents.code_tools as code_tools_mod


class _ScriptedProvider(AIProvider):
    """Provider that replays canned ReAct JSON turns; records messages."""

    def __init__(self, script):
        self._script = list(script)
        self._idx = 0
        self.seen_messages: list = []

    async def chat_completion(self, messages, **kwargs) -> str:
        self.seen_messages.append(list(messages))
        if self._idx >= len(self._script):
            return json.dumps(
                {"thought": "done", "action": None, "final": True, "answer": "收尾"}
            )
        msg = self._script[self._idx]
        self._idx += 1
        return msg

    async def stream_completion(self, messages, **kwargs):
        yield ""


class _RaisingProvider(AIProvider):
    async def chat_completion(self, messages, **kwargs) -> str:
        raise RuntimeError("provider exploded")

    async def stream_completion(self, messages, **kwargs):
        yield ""


def _react(*, tool=None, arguments=None, thought="t", final=False, answer=None) -> str:
    action = {"tool": tool, "arguments": arguments or {}} if tool else None
    payload = {"thought": thought, "action": action, "final": final}
    if answer is not None:
        payload["answer"] = answer
    return json.dumps(payload)


@pytest_asyncio.fixture
async def ai_service(db_session, seed_user):
    from app.ai.service import AIService

    provider = _ScriptedProvider([])
    return AIService(provider=provider, db=db_session, current_user=seed_user)


@pytest.fixture
def fake_workspace(tmp_path: Path, monkeypatch):
    """Patch the code_tools workspace resolver to a real tmp dir with a file."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "hello.txt").write_text("hello world", encoding="utf-8")

    async def _fake_resolve(svc, project_id):
        return tmp_path

    monkeypatch.setattr(code_tools_mod, "_resolve_project_workspace", _fake_resolve)
    return tmp_path


# ---------------------------------------------------------------------------
# run() consumer (runtime.run lines 152-166)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_completes_with_steps(ai_service, fake_workspace):
    provider = _ScriptedProvider([
        _react(tool="read_file", arguments={
            "project_id": "p1", "path": "src/hello.txt",
        }),
        _react(final=True, answer="读完了"),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=5)

    seen_steps: list[AgentStep] = []

    def _on_step(step):  # sync callback -> exercises _maybe_await sync branch
        seen_steps.append(step)

    result = await runtime.run("读文件", context="ctx", on_step=_on_step)
    assert result.status == AgentRunStatus.completed
    assert result.answer == "读完了"
    assert len(result.steps) == 2
    assert len(seen_steps) == 2
    # The tool step actually succeeded and carries the file content.
    assert "hello world" in (result.steps[0].observation or "")


@pytest.mark.asyncio
async def test_run_budget_exhausted_marks_failed(ai_service, fake_workspace):
    provider = _ScriptedProvider([
        _react(tool="read_file", arguments={"project_id": "p1", "path": "src/hello.txt"}),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=1)
    result = await runtime.run("永远做不完")
    assert result.status == AgentRunStatus.failed
    assert result.answer == "达到最大步数仍未完成。"
    assert len(result.steps) == 1


# ---------------------------------------------------------------------------
# run_events branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_events_nudges_when_no_tool_and_not_final(ai_service):
    provider = _ScriptedProvider([
        "这是一段没有 JSON 的闲聊",
        _react(final=True, answer="好的，结束"),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=5)

    events = []
    seen: list[AgentStep] = []

    async def _on_step(step):
        seen.append(step)

    async for event in runtime.run_events("目标", on_step=_on_step):
        events.append(event)

    assert len(events) == 2
    assert len(seen) == 2
    first = events[0]
    assert first["type"] == "step"
    assert first["step"].tool is None
    assert "final" not in first or not first["final"]
    assert events[1]["final"] is True
    # The nudge message was appended to the transcript before the 2nd turn.
    second_turn_msgs = provider.seen_messages[1]
    assert any("final=true" in m["content"] for m in second_turn_msgs)


@pytest.mark.asyncio
async def test_run_events_unknown_tool_reports_error(ai_service):
    provider = _ScriptedProvider([
        _react(tool="definitely_not_a_tool", arguments={}),
        _react(final=True, answer="算了"),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=5)

    events = []
    seen: list[AgentStep] = []

    async def _on_step(step):
        seen.append(step)

    async for event in runtime.run_events("目标", on_step=_on_step):
        events.append(event)

    assert len(seen) == 2

    first = events[0]
    assert first["step"].error is not None
    assert "未知工具" in first["step"].error
    assert first.get("error") == first["step"].error
    # Model was told which tools exist.
    second_turn = provider.seen_messages[1]
    assert any("不存在" in m["content"] for m in second_turn)


@pytest.mark.asyncio
async def test_run_events_tool_success_observation(ai_service, fake_workspace):
    provider = _ScriptedProvider([
        _react(tool="read_file", arguments={"project_id": "p1", "path": "src/hello.txt"}),
        _react(final=True, answer="完成"),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=5)

    persisted: list[AgentStep] = []

    async def _on_step(step):
        persisted.append(step)

    events = []
    async for event in runtime.run_events("读", on_step=_on_step):
        events.append(event)

    tool_step = events[0]["step"]
    assert tool_step.error is None
    assert "hello world" in (tool_step.observation or "")
    # Observation fed back into transcript.
    second_turn = provider.seen_messages[1]
    assert any("hello world" in m["content"] for m in second_turn)
    assert len(persisted) == 2


@pytest.mark.asyncio
async def test_run_events_tool_exception_records_error(ai_service, monkeypatch):
    async def _boom(svc, project_id):
        raise RuntimeError("clone failed")

    monkeypatch.setattr(code_tools_mod, "_resolve_project_workspace", _boom)

    provider = _ScriptedProvider([
        _react(tool="read_file", arguments={"project_id": "p1", "path": "x.txt"}),
        _react(final=True, answer="作罢"),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=5)

    events = []
    async for event in runtime.run_events("读"):
        events.append(event)

    assert events[0]["step"].error == "clone failed"
    assert events[0]["step"].observation is None


@pytest.mark.asyncio
async def test_run_events_budget_exhausted_event(ai_service, fake_workspace):
    provider = _ScriptedProvider([
        _react(tool="read_file", arguments={"project_id": "p1", "path": "src/hello.txt"}),
        _react(tool="read_file", arguments={"project_id": "p1", "path": "src/hello.txt"}),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=2)
    events = []
    async for event in runtime.run_events("循环"):
        events.append(event)
    assert [e["type"] for e in events] == ["step", "step", "step_budget_exhausted"]


@pytest.mark.asyncio
async def test_run_events_approval_gate_non_open_pr(ai_service):
    """Non-open_pr approval tools skip the review injection and raise with
    an empty extra_payload."""
    provider = _ScriptedProvider([
        _react(tool="create_work_item", arguments={"title": "t", "project_id": "p1"}),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=4)

    saw_event = None
    with pytest.raises(ApprovalRequired) as exc_info:
        async for event in runtime.run_events("建工作项"):
            if event.get("type") == "approval_required":
                saw_event = event

    assert saw_event is not None
    assert saw_event["tool"] == "create_work_item"
    assert saw_event["findings"] == []
    assert saw_event["step"].error == "awaiting_approval"
    assert exc_info.value.extra_payload == {}
    assert exc_info.value.tool.name == "create_work_item"


@pytest.mark.asyncio
async def test_run_events_open_pr_review_failure_fails_open(ai_service, monkeypatch, caplog):
    """If the injected review_diff pass raises, the gate still pauses with a
    single info finding and auto_approvable=False."""

    async def _broken_review(svc, *, project_id, title, body):
        raise RuntimeError("review blew up: api_key=private-review-value")

    monkeypatch.setattr(
        "app.ai.agents.review_diff.run_independent_review", _broken_review
    )

    provider = _ScriptedProvider([
        _react(tool="open_pr", arguments={"project_id": "p1", "title": "feat"}),
    ])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=4)

    with pytest.raises(ApprovalRequired) as exc_info:
        async for _event in runtime.run_events("提 PR"):
            pass

    payload = exc_info.value.extra_payload
    assert payload["auto_approvable"] is False
    assert len(payload["findings"]) == 1
    assert payload["findings"][0]["action"] == "ask-user"
    assert payload["findings"][0]["severity"] == "info"
    assert "private-review-value" not in caplog.text


@pytest.mark.asyncio
async def test_run_events_requires_context_seeding(ai_service):
    provider = _ScriptedProvider([_react(final=True, answer="ok")])
    runtime = AgentRuntime(provider, service=ai_service, max_steps=2)
    async for _event in runtime.run_events("目标", context="这是背景上下文"):
        pass
    user_msg = provider.seen_messages[0][1]["content"]
    assert "这是背景上下文" in user_msg
    assert "目标" in user_msg


@pytest.mark.asyncio
async def test_run_events_default_service_created_when_none():
    """AgentRuntime builds a default AIService when none is given."""
    provider = _ScriptedProvider([_react(final=True, answer="ok")])
    runtime = AgentRuntime(provider, service=None, max_steps=1)
    assert runtime.service is not None
    events = []
    async for event in runtime.run_events("g"):
        events.append(event)
    assert events[-1].get("final") is True


# ---------------------------------------------------------------------------
# _parse_action fallbacks (lines 354-373)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", {}),
        ("   ", {}),
        ('{"thought": "a", "final": true}', {"thought": "a", "final": True}),
        (
            '```json\n{"thought": "fenced", "final": false}\n```',
            {"thought": "fenced", "final": False},
        ),
        (
            '```\n{"thought": "plain fence"}\n```',
            {"thought": "plain fence"},
        ),
        (
            '好的，我的输出是 {"thought": "prose", "final": true} 谢谢',
            {"thought": "prose", "final": True},
        ),
        ("bad {not: json} bad", {}),  # braces present but unparseable
        ("no braces at all", {}),
    ],
)
def test_parse_action_variants(raw, expected):
    assert AgentRuntime._parse_action(raw) == expected


def test_approval_required_defaults():
    from app.ai.agents.tools import get_tool

    tool = get_tool("open_pr")
    step = AgentStep(index=0, thought="t")
    exc = ApprovalRequired(tool, {"a": 1}, step)
    assert exc.extra_payload == {}
    assert "open_pr" in str(exc)


# ---------------------------------------------------------------------------
# tools registry extras (string observations + OpenAI function rendering)
# ---------------------------------------------------------------------------


def test_tools_as_openai_functions_renders_registry():
    from app.ai.agents.tools import AGENT_TOOLS, tools_as_openai_functions

    specs = tools_as_openai_functions()
    assert len(specs) == len(AGENT_TOOLS)
    names = {s["function"]["name"] for s in specs}
    assert {"open_pr", "drive_coding_agent", "read_file"} <= names
    assert all(s["type"] == "function" for s in specs)


@pytest.mark.asyncio
async def test_call_tool_passes_string_observations_through():
    from app.ai.agents.tools import AgentTool as _AgentTool, call_tool

    async def _run(svc, args):
        return "plain string observation"

    tool = _AgentTool(
        name="echo_str", description="d", parameters={"type": "object"}, run=_run
    )
    observation = await call_tool(tool, None, {})
    assert observation == "plain string observation"
