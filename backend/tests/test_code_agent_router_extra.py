"""Router-level tests for ``app.code_agent.router``.

Covers all five endpoints plus the serialization helpers (_to_response,
_loads, _sanitize_event) WITHOUT spawning real agent processes: the
``CodeAgentService`` used by the router is monkeypatched in the router's own
namespace with a configurable fake.
"""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.code_agent import router as router_module
from app.code_agent.schemas import AgentInfo
from app.code_agent.service import CodeAgentError
from app.models.repository import Repository

NOW = dt.datetime(2024, 5, 1, 12, 0, 0)
BASE = "/api/v1/code-agent"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


def _fake_event(seq: int = 1, kind: str = "progress", payload: str | None = '{"text": "hi"}'):
    return SimpleNamespace(seq=seq, kind=kind, payload=payload, created_at=NOW)


def _fake_run(**overrides):
    base = dict(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        agent_name="mock-agent",
        prompt="implement feature",
        base_revision="abc123",
        status="completed",
        summary="all done",
        diff="diff --git a/x b/x",
        changed_files='["a.py", "b.py"]',
        error=None,
        timeout_seconds=120,
        started_at=NOW,
        finished_at=NOW,
        created_at=NOW,
        updated_at=NOW,
        events=[],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _install_fake_service(
    monkeypatch,
    *,
    agents=None,
    start_run_result=None,
    start_run_exc=None,
    list_runs_result=None,
    get_run_result=None,
    get_run_exc=None,
    cancel_run_result=None,
    cancel_run_exc=None,
):
    class _FakeService:
        def __init__(self, db):
            self.db = db

        def list_agents(self):
            return agents if agents is not None else []

        async def start_run(self, **kwargs):
            if start_run_exc is not None:
                raise start_run_exc
            return start_run_result

        async def list_runs(self, **kwargs):
            return list_runs_result if list_runs_result is not None else []

        async def get_run(self, run_id):
            if get_run_exc is not None:
                raise get_run_exc
            if get_run_result is None and start_run_result is not None:
                return start_run_result if start_run_result.id == run_id else None
            return get_run_result

        async def cancel_run(self, run_id, user):
            if cancel_run_exc is not None:
                raise cancel_run_exc
            return cancel_run_result

    monkeypatch.setattr(router_module, "CodeAgentService", _FakeService)
    return _FakeService


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver", timeout=15) as c:
        yield c


@pytest_asyncio.fixture
async def repo_row(db_session, seed_project):
    repo = Repository(
        project_id=seed_project.id,
        name="unit-repo",
        url="",
        local_path="/tmp/unit-repo",
        default_branch="main",
    )
    db_session.add(repo)
    await db_session.flush()
    await db_session.refresh(repo)
    return repo


# ---------------------------------------------------------------------------
# GET /agents
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_agents_endpoint(client, monkeypatch):
    _install_fake_service(
        monkeypatch,
        agents=[AgentInfo(name="mock", transport="stdio", enabled=True, default=True)],
    )
    resp = await client.get(f"{BASE}/agents")
    assert resp.status_code == 200
    data = resp.json()
    assert data == [
        {"name": "mock", "transport": "stdio", "enabled": True, "default": True}
    ]


# ---------------------------------------------------------------------------
# POST /runs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_start_run_repo_not_found(client, monkeypatch):
    _install_fake_service(monkeypatch)
    resp = await client.post(
        f"{BASE}/runs",
        json={"repository_id": str(uuid.uuid4()), "prompt": "do something"},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_start_run_project_mismatch(client, repo_row, monkeypatch):
    _install_fake_service(monkeypatch)
    resp = await client.post(
        f"{BASE}/runs",
        json={
            "repository_id": str(repo_row.id),
            "prompt": "do something",
            "project_id": str(uuid.uuid4()),  # different from the repo's project
        },
    )
    assert resp.status_code == 400
    assert "不一致" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_start_run_happy(client, repo_row, seed_user, seed_project, monkeypatch):
    run = _fake_run(
        repository_id=repo_row.id,
        project_id=seed_project.id,
        user_id=seed_user.id,
        status="pending",
    )
    _install_fake_service(monkeypatch, start_run_result=run)
    resp = await client.post(
        f"{BASE}/runs",
        json={"repository_id": str(repo_row.id), "prompt": "add a login page", "timeout_seconds": 60},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["id"] == str(run.id)
    assert body["status"] == "pending"
    assert body["prompt"] == run.prompt


@pytest.mark.asyncio
async def test_start_run_service_error_is_400(client, repo_row, monkeypatch):
    _install_fake_service(monkeypatch, start_run_exc=CodeAgentError("未配置的 agent"))
    resp = await client.post(
        f"{BASE}/runs",
        json={"repository_id": str(repo_row.id), "prompt": "do something"},
    )
    assert resp.status_code == 400
    assert "未配置的 agent" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_start_run_preserves_precondition_conflict_status(client, repo_row, monkeypatch):
    _install_fake_service(
        monkeypatch,
        start_run_exc=CodeAgentError("事项尚有未解决的必答澄清问题", status_code=409),
    )
    resp = await client.post(
        f"{BASE}/runs",
        json={"repository_id": str(repo_row.id), "prompt": "do something"},
    )
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# GET /runs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_runs_endpoint_truncates_details(client, seed_project, monkeypatch):
    run = _fake_run(prompt="p" * 600, diff="d" * 100, changed_files='["x.py"]')
    _install_fake_service(monkeypatch, list_runs_result=[run])
    resp = await client.get(f"{BASE}/runs", params={"project_id": str(seed_project.id)})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert len(item["prompt"]) == 500  # list view truncates the prompt
    assert item["diff"] is None  # details omitted in list view
    assert item["changed_files"] is None
    assert item["events"] == []


# ---------------------------------------------------------------------------
# GET /runs/{id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_run_not_found(client, monkeypatch):
    _install_fake_service(monkeypatch, get_run_exc=CodeAgentError("运行不存在"))
    resp = await client.get(f"{BASE}/runs/{uuid.uuid4()}")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_run_own_run_with_events(client, seed_user, monkeypatch):
    run = _fake_run(
        user_id=seed_user.id,
        events=[_fake_event(payload='{"token": "sekret", "text": "hi"}')],
    )
    _install_fake_service(monkeypatch, get_run_result=run)
    resp = await client.get(f"{BASE}/runs/{run.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["changed_files"] == ["a.py", "b.py"]
    assert len(body["events"]) == 1
    # Sensitive payload keys are masked on the way out.
    assert body["events"][0]["payload"] == {"token": "***", "text": "hi"}


@pytest.mark.asyncio
async def test_get_run_other_user_without_project_is_403(client, monkeypatch):
    run = _fake_run(user_id=uuid.uuid4(), project_id=None)
    _install_fake_service(monkeypatch, get_run_result=run)
    resp = await client.get(f"{BASE}/runs/{run.id}")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_get_run_other_user_allowed_for_project_owner(client, seed_project, monkeypatch):
    # seed_user owns seed_project, so the administer check passes.
    run = _fake_run(user_id=uuid.uuid4(), project_id=seed_project.id)
    _install_fake_service(monkeypatch, get_run_result=run)
    resp = await client.get(f"{BASE}/runs/{run.id}")
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# POST /runs/{id}/cancel
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancel_run_not_found(client, monkeypatch):
    _install_fake_service(monkeypatch, get_run_exc=CodeAgentError("运行不存在"))
    resp = await client.post(f"{BASE}/runs/{uuid.uuid4()}/cancel")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_cancel_run_other_user_is_403(client, monkeypatch):
    run = _fake_run(user_id=uuid.uuid4())
    _install_fake_service(monkeypatch, get_run_result=run)
    resp = await client.post(f"{BASE}/runs/{run.id}/cancel")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_cancel_run_happy(client, seed_user, monkeypatch):
    run = _fake_run(user_id=seed_user.id, status="pending")
    cancelled = _fake_run(
        id=run.id, user_id=seed_user.id, status="cancelled", finished_at=NOW
    )
    _install_fake_service(monkeypatch, get_run_result=run, cancel_run_result=cancelled)
    resp = await client.post(f"{BASE}/runs/{run.id}/cancel")
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"


@pytest.mark.asyncio
async def test_cancel_run_service_error_is_400(client, seed_user, monkeypatch):
    run = _fake_run(user_id=seed_user.id, status="completed")
    _install_fake_service(
        monkeypatch, get_run_result=run, cancel_run_exc=CodeAgentError("已终止")
    )
    resp = await client.post(f"{BASE}/runs/{run.id}/cancel")
    assert resp.status_code == 400
    assert "已终止" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Serialization helpers: _to_response / _loads / _sanitize_event
# ---------------------------------------------------------------------------


def test_to_response_changed_files_parse_failures():
    run = _fake_run(changed_files="{not-json")
    resp = router_module._to_response(run)
    assert resp.changed_files is None

    run = _fake_run(changed_files=123)  # json.loads raises TypeError
    resp = router_module._to_response(run)
    assert resp.changed_files is None

    run = _fake_run(changed_files=None)
    resp = router_module._to_response(run)
    assert resp.changed_files is None


def test_to_response_truncates_diff_error_and_events():
    events = [_fake_event(seq=i) for i in range(250)]
    run = _fake_run(diff="d" * 1_000_005, error="e" * 5000, events=events)
    resp = router_module._to_response(run)
    assert len(resp.diff) == 1_000_000
    assert len(resp.error) == 4000
    assert len(resp.events) == 200
    assert resp.events[0].seq == 50  # keeps only the LAST 200 events (0-based seqs)


def test_to_response_list_view_omits_details():
    run = _fake_run(prompt="p" * 600, diff="some diff", events=[_fake_event()])
    resp = router_module._to_response(run, include_details=False)
    assert len(resp.prompt) == 500
    assert resp.diff is None
    assert resp.changed_files is None
    assert resp.events == []


def test_loads_variants():
    assert router_module._loads(None) is None
    assert router_module._loads("") is None
    assert router_module._loads("not json at all") is None
    assert router_module._loads(123) is None  # TypeError branch
    assert router_module._loads("[1, 2]") is None  # non-dict JSON
    assert router_module._loads('{"a": 1}') == {"a": 1}


def test_sanitize_event_masks_sensitive_keys_and_limits_size():
    value = {
        "api_key": "abc",
        "Authorization": "Bearer xyz",
        "nested": {"password": "hunter2", "ok": "fine"},
        "items": [{"secret": "s"} for _ in range(250)],
        "blob": "x" * 20_001,
        "number": 7,
        "empty_token": {"token": ""},  # falsy value is not masked
    }
    out = router_module._sanitize_event(value)
    assert out["api_key"] == "***"
    assert out["Authorization"] == "***"
    assert out["nested"]["password"] == "***"
    assert out["nested"]["ok"] == "fine"
    assert len(out["items"]) == 200  # lists capped at 200 items
    assert out["blob"].endswith("...[truncated]")
    assert len(out["blob"]) == 20_000 + len("...[truncated]")
    assert out["number"] == 7
    assert out["empty_token"]["token"] == ""
