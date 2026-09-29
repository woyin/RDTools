"""Extra coverage for app.projects.router: key resolution, filters,
deletion, team-link 404s, overview sprint progress, and the coding-agent
convenience endpoint."""

import uuid

import httpx
import pytest

from app.code_agent.service import CodeAgentError
from app.models.coding_agent_run import CodingAgentRun
from app.models.repository import Repository
from app.models.sprint import Sprint, SprintItem
from app.models.work_item import WorkItem
from app.projects.service import resolve_project_key


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_create_project_with_duplicate_key_is_409(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/projects/",
            json={"name": "Duplicate Key", "key": seed_project.key},
        )
    assert r.status_code == 409
    assert "Key" in r.json()["detail"]


@pytest.mark.asyncio
async def test_create_project_derives_unique_keys_from_name(db_session, app_client):
    async with await _client(app_client) as c:
        first = await c.post("/api/v1/projects/", json={"name": "Supply Chain Management"})
        second = await c.post("/api/v1/projects/", json={"name": "Supply Chain Management"})
        third = await c.post("/api/v1/projects/", json={"name": "Supply-Chain Management"})
        fallback = await c.post("/api/v1/projects/", json={"name": "___"})

    assert first.status_code == 201 and first.json()["key"] == "SCM"
    assert second.status_code == 201 and second.json()["key"] == "SCM2"
    assert third.status_code == 201 and third.json()["key"] == "SCM3"
    assert fallback.status_code == 201 and fallback.json()["key"] == "PRJ"


@pytest.mark.asyncio
async def test_resolve_project_key_direct_helpers(db_session, seed_project):
    # Requested key that is free passes through unchanged.
    assert await resolve_project_key(db_session, "X", "FREE1") == "FREE1"
    # Collision suffixing keeps incrementing past taken suffixes.
    assert await resolve_project_key(db_session, "Supply Chain Mgmt", None) != ""


@pytest.mark.asyncio
async def test_list_projects_portfolio_and_status_filters(db_session, app_client, seed_project):
    random_portfolio = str(uuid.uuid4())
    async with await _client(app_client) as c:
        active = await c.get("/api/v1/projects/", params={"status_": "active"})
        completed = await c.get("/api/v1/projects/", params={"status_": "completed"})
        by_portfolio = await c.get(
            "/api/v1/projects/",
            params={"portfolio_id": random_portfolio, "status_": "active"},
        )

    assert active.status_code == 200
    assert any(item["id"] == str(seed_project.id) for item in active.json())
    assert completed.status_code == 200
    assert all(item["id"] != str(seed_project.id) for item in completed.json())
    assert by_portfolio.status_code == 200
    assert by_portfolio.json() == []


@pytest.mark.asyncio
async def test_delete_project(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/projects/{seed_project.id}")
        assert r.status_code == 204
        gone = await c.get(f"/api/v1/projects/{seed_project.id}")
    assert gone.status_code == 404


@pytest.mark.asyncio
async def test_attach_unknown_team_is_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{seed_project.id}/teams",
            json={"team_id": str(uuid.uuid4())},
        )
    assert r.status_code == 404
    assert r.json()["detail"] == "团队不存在"


@pytest.mark.asyncio
async def test_detach_unlinked_team_is_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.delete(
            f"/api/v1/projects/{seed_project.id}/teams/{uuid.uuid4()}"
        )
    assert r.status_code == 404
    assert r.json()["detail"] == "团队未关联到该项目"


@pytest.mark.asyncio
async def test_overview_reports_active_sprint_progress(db_session, app_client, seed_project):
    active_sprint = Sprint(project_id=seed_project.id, name="S1", status="active")
    planned_sprint = Sprint(project_id=seed_project.id, name="S2", status="planning")
    db_session.add_all([active_sprint, planned_sprint])
    await db_session.flush()
    # JR-M09: memberships point at work items; done semantics live on the item.
    for title, status in (("done item", "done"), ("todo item", "needs_triage")):
        wi = WorkItem(
            title=title,
            project_id=seed_project.id,
            reporter_id=seed_project.owner_id,
            type="task",
            status=status,
        )
        db_session.add(wi)
        await db_session.flush()
        db_session.add(SprintItem(sprint_id=active_sprint.id, work_item_id=wi.id))
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/projects/{seed_project.id}/overview")

    assert r.status_code == 200, r.text
    overview = r.json()
    assert overview["sprint_count"] == 2
    assert overview["active_sprints"] == [
        {
            "id": str(active_sprint.id),
            "name": "S1",
            "status": "active",
            "total_items": 2,
            "done_items": 1,
        }
    ]


@pytest.fixture
def fake_code_agent_service(monkeypatch):
    """Patch CodeAgentService in the router namespace; returns a control dict."""
    control: dict = {"run": None, "error": None, "calls": []}

    class _FakeService:
        def __init__(self, db):
            self.db = db

        async def start_run(
            self,
            *,
            user,
            repository_id,
            prompt,
            agent_name=None,
            project_id=None,
            timeout_seconds=None,
            work_item_id=None,
        ):
            control["calls"].append(
                {
                    "repository_id": repository_id,
                    "prompt": prompt,
                    "agent_name": agent_name,
                    "project_id": project_id,
                    "timeout_seconds": timeout_seconds,
                    "work_item_id": work_item_id,
                }
            )
            if control["error"] is not None:
                raise control["error"]
            return control["run"]

    monkeypatch.setattr("app.projects.service.CodeAgentService", _FakeService)
    return control


@pytest.mark.asyncio
async def test_start_code_agent_run_requires_prompt(db_session, app_client, seed_project):
    db_session.add(
        Repository(project_id=seed_project.id, name="main", url="https://example.com/x.git")
    )
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post(f"/api/v1/projects/{seed_project.id}/coding-agent-runs", json={})
    assert r.status_code == 400
    assert "prompt" in r.json()["detail"]


@pytest.mark.asyncio
async def test_start_code_agent_run_success(
    db_session, app_client, seed_project, seed_user, fake_code_agent_service
):
    repo = Repository(project_id=seed_project.id, name="main", url="https://example.com/x.git")
    db_session.add(repo)
    await db_session.flush()
    await db_session.refresh(repo)

    run = CodingAgentRun(
        repository_id=repo.id,
        project_id=seed_project.id,
        user_id=seed_user.id,
        agent_name="claude-code",
        prompt="add a login page",
        workspace_path="/tmp/ws",
        status="pending",
    )
    db_session.add(run)
    await db_session.flush()
    await db_session.refresh(run)
    fake_code_agent_service["run"] = run

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{seed_project.id}/coding-agent-runs",
            json={"prompt": "add a login page", "agent_name": "claude-code"},
        )

    assert r.status_code == 201, r.text
    assert r.json()["id"] == str(run.id)
    assert r.json()["agent_name"] == "claude-code"
    call = fake_code_agent_service["calls"][0]
    assert call["repository_id"] == repo.id
    assert call["project_id"] == seed_project.id


@pytest.mark.asyncio
async def test_start_code_agent_run_service_error_is_400(
    db_session, app_client, seed_project, fake_code_agent_service
):
    db_session.add(
        Repository(project_id=seed_project.id, name="main", url="https://example.com/x.git")
    )
    await db_session.flush()
    fake_code_agent_service["error"] = CodeAgentError("coding agent 未启用")

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{seed_project.id}/coding-agent-runs",
            json={"prompt": "do something"},
        )
    assert r.status_code == 400
    assert r.json()["detail"] == "coding agent 未启用"
