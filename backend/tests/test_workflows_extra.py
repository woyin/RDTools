"""Extra coverage tests for app/workflows/router.py.

Targets: team-scoped owner resolution (_ensure_owner), 400 when a workflow
has neither project nor team, project_id list filter, update/delete
endpoints (success + 404), team_id graph filter and node position hints.
"""

import uuid

import httpx
import pytest

from app.models.team import ProjectTeam, Team


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _make_team(db_session, project_id=None):
    team = Team(name="Extra Team", key=f"XT{uuid.uuid4().hex[:6].upper()}")
    db_session.add(team)
    await db_session.flush()
    if project_id is not None:
        db_session.add(ProjectTeam(project_id=project_id, team_id=team.id))
        await db_session.flush()
    await db_session.refresh(team)
    return team


@pytest.mark.asyncio
async def test_create_transition_without_owner_is_400(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "entity_type": "work_item",
                "name": "无归属流转",
                "from_status": "aa",
                "to_status": "bb",
            },
        )
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_team_only_transition_resolves_project_via_link(
    db_session, app_client, seed_project
):
    """project_id omitted, team linked to seed_project -> owner check passes."""
    team = await _make_team(db_session, project_id=seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "team_id": str(team.id),
                "entity_type": "issue",
                "name": "团队流转",
                "from_status": "open",
                "to_status": "triaged",
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["team_id"] == str(team.id)


@pytest.mark.asyncio
async def test_unlinked_team_transition_is_400(db_session, app_client, seed_project):
    team = await _make_team(db_session)  # no ProjectTeam link
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "team_id": str(team.id),
                "entity_type": "issue",
                "name": "孤立团队流转",
                "from_status": "open",
                "to_status": "closed",
            },
        )
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_list_transitions_filter_by_project(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "project_id": pid,
                "entity_type": "release",
                "name": "发布流转",
                "from_status": "in_progress",
                "to_status": "ready",
            },
        )
        assert r.status_code == 201, r.text
        r = await c.get(f"/api/v1/workflows/?project_id={pid}")
        assert r.status_code == 200
        rows = r.json()
        assert rows
        assert all(row["project_id"] == pid for row in rows)


@pytest.mark.asyncio
async def test_update_transition_success_and_not_found(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "project_id": pid,
                "entity_type": "approval",
                "name": "审批通过",
                "from_status": "pending",
                "to_status": "approved",
            },
        )
        assert r.status_code == 201, r.text
        tid = r.json()["id"]

        r = await c.put(
            f"/api/v1/workflows/{tid}", json={"name": "审批通过V2", "sort_order": 30}
        )
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "审批通过V2"
        assert r.json()["sort_order"] == 30

        r = await c.put(f"/api/v1/workflows/{uuid.uuid4()}", json={"name": "x"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_transition_success_and_not_found(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "project_id": pid,
                "entity_type": "test_run",
                "name": "开始执行",
                "from_status": "planned",
                "to_status": "in_progress",
            },
        )
        assert r.status_code == 201, r.text
        tid = r.json()["id"]

        r = await c.delete(f"/api/v1/workflows/{tid}")
        assert r.status_code == 204

        r = await c.delete(f"/api/v1/workflows/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_graph_team_filter_and_node_positions(db_session, app_client, seed_project):
    team = await _make_team(db_session, project_id=seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "team_id": str(team.id),
                "entity_type": "work_item",
                "name": "带坐标流转",
                "from_status": "needs_triage",
                "to_status": "in_progress",
                "node_color": "#ff0000",
                "node_position_x": 120,
                "node_position_y": 40,
            },
        )
        assert r.status_code == 201, r.text

        r = await c.get(
            f"/api/v1/workflows/graph?team_id={team.id}&entity_type=work_item"
        )
        assert r.status_code == 200, r.text
        graph = r.json()
        assert graph["team_id"] == str(team.id)
        nodes = {n["status"]: n for n in graph["nodes"]}
        assert nodes["needs_triage"]["position_x"] == 120
        assert nodes["needs_triage"]["position_y"] == 40
        assert nodes["needs_triage"]["color"] == "#ff0000"
        assert len(graph["edges"]) == 1
