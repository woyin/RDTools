"""Extra tests for the agent HTTP router (endpoints + SSE + response mapping).

API tests use the shared ``app_client`` override app with httpx ASGITransport.
The background run spawned by POST /run is driven by a scripted provider via
the monkeypatched ``_get_provider`` and a session-reusing ``async_session``.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import cast

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

import app.ai.agents.service as svc_mod
import app.core.database as dbmod
from app.ai.agents.router import _loads, _to_response, stream_agent_run
from app.ai.providers.base import AIProvider
from app.events.service import event_service
from app.models.agent_run import AgentRun, AgentRunStep
from app.models.agent_run import AgentRunStatus as ModelStatus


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


class _SessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


async def _drain_tasks(timeout: float = 5.0) -> None:
    current = asyncio.current_task()
    pending = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
    if pending:
        await asyncio.wait_for(asyncio.gather(*pending), timeout=timeout)


def _react_final(answer: str) -> str:
    return json.dumps(
        {"thought": "ok", "action": None, "final": True, "answer": answer}
    )


# ---------------------------------------------------------------------------
# POST /run — background start path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_post_run_starts_background_run(
    app_client, db_session, seed_user, seed_project, monkeypatch
):
    provider = _ScriptedProvider([_react_final("接口完成")])
    monkeypatch.setattr(svc_mod, "_get_provider", lambda: provider)
    monkeypatch.setattr(dbmod, "async_session", lambda: _SessionCM(db_session))

    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/ai/agents/run",
            json={
                "goal": "帮我分析这条需求",
                "project_id": str(seed_project.id),
                "context": "一些上下文",
                "max_steps": 3,
            },
        )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "running"
    assert body["goal"] == "帮我分析这条需求"
    run_id = uuid.UUID(body["id"])

    # Let the spawned background task finish before asserting/teardown.
    await _drain_tasks()

    row = await db_session.get(AgentRun, run_id)
    assert row is not None
    assert row.status == ModelStatus.completed.value
    assert row.answer == "接口完成"

    from sqlalchemy import select as _select

    steps = (await db_session.execute(
        _select(AgentRunStep).where(AgentRunStep.run_id == run_id)
    )).scalars().all()
    assert len(steps) == 1


@pytest.mark.asyncio
async def test_post_run_rejects_invalid_max_steps(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/ai/agents/run", json={"goal": "g", "max_steps": 99}
        )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# GET /runs + /runs/{id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_runs_endpoint_filters_by_project(
    app_client, db_session, seed_user, seed_project
):
    in_project = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id, goal="in",
        status=ModelStatus.completed.value,
    )
    outside = AgentRun(
        user_id=seed_user.id, goal="out", status=ModelStatus.failed.value,
    )
    db_session.add_all([in_project, outside])
    await db_session.commit()

    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp_all = await client.get("/api/v1/ai/agents/runs")
        resp_filtered = await client.get(
            "/api/v1/ai/agents/runs",
            params={"project_id": str(seed_project.id), "limit": 10},
        )

    assert resp_all.status_code == 200
    assert resp_all.json()["total"] == 2
    assert resp_filtered.status_code == 200
    filtered = resp_filtered.json()
    assert filtered["total"] == 1
    assert uuid.UUID(filtered["items"][0]["id"]) == in_project.id


@pytest.mark.asyncio
async def test_get_run_not_found(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(f"/api/v1/ai/agents/runs/{uuid.uuid4()}")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_run_detail_handles_bad_arguments_json(
    app_client, db_session, seed_user, seed_project
):
    run = AgentRun(
        project_id=seed_project.id, user_id=seed_user.id, goal="g",
        status=ModelStatus.completed.value, step_count=2, answer="ok",
    )
    db_session.add(run)
    await db_session.flush()
    db_session.add_all([
        AgentRunStep(
            run_id=run.id, index=0, thought="t", tool="x",
            arguments_json="not-valid-json",
        ),
        AgentRunStep(run_id=run.id, index=1, arguments_json=None),
    ])
    await db_session.commit()

    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(f"/api/v1/ai/agents/runs/{run.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["steps"]) == 2
    assert body["steps"][0]["arguments"] is None  # invalid JSON -> null
    assert body["steps"][1]["arguments"] is None  # missing JSON -> null


# ---------------------------------------------------------------------------
# _to_response / _loads internals
# ---------------------------------------------------------------------------


class _StubRunWithBrokenSteps:
    """Emulates a detached ORM row whose lazy .steps raises MissingGreenlet."""

    def __init__(self):
        self.id = uuid.uuid4()
        self.project_id = None
        self.goal = "g"
        self.status = "completed"
        self.execution_mode = "legacy"
        self.answer = "a"
        self.step_count = 0
        self.approval_request_id = None
        self.started_at = None
        self.finished_at = None
        self.work_item_id = None
        self.repository_id = None
        self.executor_user_id = None
        self.input_version = None
        self.attempt = 1
        self.retry_of = None
        self.created_at = datetime.now(UTC)

    @property
    def steps(self):
        raise RuntimeError("greenlet not started")


def test_to_response_falls_back_when_steps_unloadable():
    resp = _to_response(_StubRunWithBrokenSteps())
    assert resp.steps == []
    assert resp.status == "completed"
    assert resp.goal == "g"


def test_loads_variants():
    assert _loads(None) is None
    assert _loads("") is None
    assert _loads("definitely not json") is None
    assert _loads('{"a": 1}') == {"a": 1}


# ---------------------------------------------------------------------------
# SSE stream endpoint
# ---------------------------------------------------------------------------


class _FakeRequest:
    def __init__(self, disconnect_after: int = 10**9):
        self._disconnect_after = disconnect_after
        self._calls = 0
        self.headers = {}

    async def is_disconnected(self) -> bool:
        self._calls += 1
        return self._calls > self._disconnect_after


async def _consume(response) -> list[str]:
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk)
    return chunks


@pytest.mark.asyncio
async def test_sse_stream_yields_events_until_done(db_session, seed_user, monkeypatch):
    run_id = uuid.uuid4()

    from app.ai.agents.service import AgentService as _AS

    class _Run:
        user_id = seed_user.id
        project_id = None

    async def fake_get_run(_self, _run_id):
        return _Run()

    async def fake_subscribe(_run_id, *, after_seq=0, disconnect_check=None):
        yield {"seq": 1, "type": "step", "step": {"index": 0}}
        yield {"seq": 2, "type": "done", "status": "completed"}

    monkeypatch.setattr(_AS, "get_run", fake_get_run)
    monkeypatch.setattr(event_service, "subscribe_run_events", fake_subscribe)

    response = await stream_agent_run(
        run_id=run_id, request=cast(Request, _FakeRequest()), after_seq=0,
        current_user=seed_user, db=db_session
    )
    assert response.media_type == "text/event-stream"

    chunks = await asyncio.wait_for(_consume(response), timeout=5)

    assert len(chunks) == 2
    assert chunks[0].startswith("id: 1\ndata: ")
    first = json.loads(chunks[0].split("data: ", 1)[1].strip())
    assert first["type"] == "step"
    second = json.loads(chunks[1].split("data: ", 1)[1].strip())
    assert second == {"seq": 2, "type": "done", "status": "completed"}


@pytest.mark.asyncio
async def test_sse_stream_stops_when_client_disconnects(db_session, seed_user, monkeypatch):
    run_id = uuid.uuid4()

    from app.ai.agents.service import AgentService as _AS

    class _Run:
        user_id = seed_user.id
        project_id = None

    async def fake_get_run(_self, _run_id):
        return _Run()

    async def fake_subscribe(_run_id, *, after_seq=0, disconnect_check=None):
        if disconnect_check is not None and await disconnect_check():
            return
        yield {"seq": 1, "type": "step"}

    monkeypatch.setattr(_AS, "get_run", fake_get_run)
    monkeypatch.setattr(event_service, "subscribe_run_events", fake_subscribe)

    response = await stream_agent_run(
        run_id=run_id, request=cast(Request, _FakeRequest(disconnect_after=0)), after_seq=0,
        current_user=seed_user, db=db_session
    )

    chunks = await asyncio.wait_for(_consume(response), timeout=5)

    assert chunks == []  # disconnected before anything was yielded
