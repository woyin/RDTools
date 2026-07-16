"""Tests for full project management: milestones, team links, overview,
status transitions, and project-scoped sub-resource listings."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_milestone_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # empty initially
        r = await c.get(f"/api/v1/projects/{pid}/milestones")
        assert r.status_code == 200
        assert r.json() == []

        # create
        r = await c.post(
            f"/api/v1/projects/{pid}/milestones",
            json={"name": "MVP", "status": "open"},
        )
        assert r.status_code == 201
        ms = r.json()
        ms_id = ms["id"]
        assert ms["name"] == "MVP"
        assert ms["status"] == "open"

        # list shows it
        r = await c.get(f"/api/v1/projects/{pid}/milestones")
        assert any(m["id"] == ms_id for m in r.json())

        # update to completed sets completed_at
        r = await c.put(
            f"/api/v1/projects/{pid}/milestones/{ms_id}",
            json={"status": "completed"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "completed"
        assert r.json()["completed_at"] is not None

        # delete
        r = await c.delete(f"/api/v1/projects/{pid}/milestones/{ms_id}")
        assert r.status_code == 204
        r = await c.get(f"/api/v1/projects/{pid}/milestones")
        assert r.json() == []


@pytest.mark.asyncio
async def test_milestone_404_on_wrong_project(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    other_ms = uuid.uuid4()
    async with await _client(app_client) as c:
        r = await c.put(
            f"/api/v1/projects/{pid}/milestones/{other_ms}",
            json={"name": "x"},
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_team_attach_detach(db_session, app_client, seed_project, seed_user):
    seed_user.role = "admin"
    await db_session.flush()
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # create a team
        r = await c.post(
            "/api/v1/teams/",
            json={"name": "Core Team", "key": f"T{uuid.uuid4().hex[:4].upper()}"},
        )
        assert r.status_code == 201, r.text
        team_id = r.json()["id"]

        # attach
        r = await c.post(
            f"/api/v1/projects/{pid}/teams",
            json={"team_id": team_id, "role": "admin"},
        )
        assert r.status_code == 201, r.text
        assert r.json()["team_name"] == "Core Team"

        # double attach -> 409
        r = await c.post(
            f"/api/v1/projects/{pid}/teams",
            json={"team_id": team_id},
        )
        assert r.status_code == 409

        # list
        r = await c.get(f"/api/v1/projects/{pid}/teams")
        assert any(t["team_id"] == team_id for t in r.json())

        # detach
        r = await c.delete(f"/api/v1/projects/{pid}/teams/{team_id}")
        assert r.status_code == 204
        r = await c.get(f"/api/v1/projects/{pid}/teams")
        assert r.json() == []


@pytest.mark.asyncio
async def test_overview_aggregation(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # create a milestone so open_milestone_count > 0
        await c.post(
            f"/api/v1/projects/{pid}/milestones", json={"name": "M1"}
        )
        r = await c.get(f"/api/v1/projects/{pid}/overview")
        assert r.status_code == 200, r.text
        ov = r.json()
        assert ov["project_id"] == pid
        assert ov["open_milestone_count"] == 1
        assert isinstance(ov["work_item_counts"], dict)
        assert ov["sprint_count"] >= 0
        assert ov["repository_count"] >= 0
        assert ov["member_count"] >= 0
        assert isinstance(ov["active_sprints"], list)


@pytest.mark.asyncio
async def test_status_transition_guard(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # project starts active
        # active -> archived allowed
        r = await c.put(f"/api/v1/projects/{pid}", json={"status": "archived"})
        assert r.status_code == 200
        assert r.json()["status"] == "archived"

        # archived -> completed NOT allowed
        r = await c.put(f"/api/v1/projects/{pid}", json={"status": "completed"})
        assert r.status_code == 400

        # archived -> active allowed
        r = await c.put(f"/api/v1/projects/{pid}", json={"status": "active"})
        assert r.status_code == 200
        assert r.json()["status"] == "active"

        # active -> completed allowed
        r = await c.put(f"/api/v1/projects/{pid}", json={"status": "completed"})
        assert r.status_code == 200
        assert r.json()["status"] == "completed"


@pytest.mark.asyncio
async def test_sub_resource_listings(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # repositories empty list
        r = await c.get(f"/api/v1/projects/{pid}/repositories")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

        # coding-agent-runs empty list
        r = await c.get(f"/api/v1/projects/{pid}/coding-agent-runs")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

        # approvals empty list
        r = await c.get(f"/api/v1/projects/{pid}/approvals")
        assert r.status_code == 200
        assert isinstance(r.json(), list)


@pytest.mark.asyncio
async def test_project_not_found(db_session, app_client):
    missing = str(uuid.uuid4())
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/projects/{missing}")
        assert r.status_code == 404
        r = await c.get(f"/api/v1/projects/{missing}/overview")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_project_code_agent_run_no_repo(db_session, app_client, seed_project):
    """Fusion: starting a coding-agent run from a project with no repository
    is rejected with 400 (clear guidance), not an opaque failure."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/projects/{pid}/coding-agent-runs",
            json={"prompt": "add a login page"},
        )
        # Either "no repo" (400) or "code_agent disabled" (400).
        assert r.status_code == 400, r.text
        assert "仓库" in r.text or "coding agent" in r.text.lower() or "启用" in r.text

@pytest.mark.asyncio
async def test_project_list_and_detail_exclude_non_member_projects(db_session, app_client, seed_user):
    from app.core.deps import get_current_user
    from app.models.project import Project
    from app.models.user import User

    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add(outsider)
    await db_session.flush()
    hidden = Project(
        name="Hidden Project",
        key=f"H{uuid.uuid4().hex[:6].upper()}",
        owner_id=outsider.id,
    )
    db_session.add(hidden)
    await db_session.flush()

    async with await _client(app_client) as c:
        listing = await c.get("/api/v1/projects/")
        detail = await c.get(f"/api/v1/projects/{hidden.id}")

    assert listing.status_code == 200
    assert str(hidden.id) not in {item["id"] for item in listing.json()}
    assert detail.status_code == 403


@pytest.mark.asyncio
async def test_project_member_can_view_but_not_delete(db_session, app_client, seed_project):
    from app.models.team import ProjectMember

    # Fixture user owns project. Create viewer and switch auth override.
    from app.core.deps import get_current_user
    from app.models.user import User

    viewer = User(
        username=f"viewer-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add(viewer)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=viewer.id, role="viewer"))
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: viewer

    async with await _client(app_client) as c:
        detail = await c.get(f"/api/v1/projects/{seed_project.id}")
        deletion = await c.delete(f"/api/v1/projects/{seed_project.id}")

    assert detail.status_code == 200
    assert deletion.status_code == 403
