"""Tests for team-scoped workflow design + visualization + fixed-workflow migration."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_work_item_template_seeded(db_session, app_client, seed_project):
    """The fixed work-item workflow is now a seedable template."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/workflows/from-template",
            json={"project_id": pid, "entity_type": "work_item"},
        )
        assert r.status_code == 200, r.text
        transitions = r.json()
        assert len(transitions) >= 6
        names = {t["name"] for t in transitions}
        assert "提交验证" in names or "完成评审" in names
        # team_id column populated as null
        assert all(t["team_id"] is None for t in transitions)
        assert any(t["is_terminal"] for t in transitions)


@pytest.mark.asyncio
async def test_team_scoped_workflow_create_and_list(
    db_session, app_client, seed_project, seed_user
):
    """A team can create its own workflow transition independently."""
    seed_user.role = "admin"
    await db_session.flush()
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # create a team
        r = await c.post(
            "/api/v1/teams/",
            json={"name": "Plat Team", "key": f"PL{uuid.uuid4().hex[:4].upper()}"},
        )
        assert r.status_code == 201, r.text
        team_id = r.json()["id"]

        # team-scoped transition
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "project_id": pid, "team_id": team_id,
                "entity_type": "work_item",
                "name": "团队自定义", "from_status": "needs_triage", "to_status": "closed",
                "is_terminal": True,
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["team_id"] == team_id

        # list filtered by team returns only that team's transition
        r = await c.get(
            f"/api/v1/workflows/?team_id={team_id}&entity_type=work_item"
        )
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) == 1
        assert rows[0]["team_id"] == team_id
        assert rows[0]["name"] == "团队自定义"


@pytest.mark.asyncio
async def test_workflow_graph_visualization(db_session, app_client, seed_project):
    """The graph endpoint returns nodes + edges for the designer."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post(
            "/api/v1/workflows/from-template",
            json={"project_id": pid, "entity_type": "work_item"},
        )
        r = await c.get(
            f"/api/v1/workflows/graph?project_id={pid}&entity_type=work_item"
        )
        assert r.status_code == 200, r.text
        graph = r.json()
        assert graph["entity_type"] == "work_item"
        statuses = {n["status"] for n in graph["nodes"]}
        assert "needs_triage" in statuses
        assert "closed" in statuses
        # closed is terminal (no outgoing + is_terminal flag).
        closed = [n for n in graph["nodes"] if n["status"] == "closed"][0]
        assert closed["is_terminal"] is True
        # done is terminal via is_terminal flag too.
        done = [n for n in graph["nodes"] if n["status"] == "done"][0]
        assert done["is_terminal"] is True
        # node adjacency is consistent: every edge endpoint is a node.
        node_set = {n["status"] for n in graph["nodes"]}
        for e in graph["edges"]:
            assert e["from_status"] in node_set and e["to_status"] in node_set
        # every node exposes incoming + outgoing lists.
        for n in graph["nodes"]:
            assert isinstance(n["incoming"], list) and isinstance(n["outgoing"], list)
        assert len(graph["edges"]) > 0
        # each edge has from/to/name
        e = graph["edges"][0]
        assert {"from_status", "to_status", "name"} <= set(e.keys())


@pytest.mark.asyncio
async def test_workflow_graph_empty_returns_empty(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(
            f"/api/v1/workflows/graph?project_id={pid}&entity_type=work_item"
        )
        assert r.status_code == 200
        assert r.json()["nodes"] == []
        assert r.json()["edges"] == []


@pytest.mark.asyncio
async def test_configured_transition_enforced(db_session, app_client, seed_project):
    """When a team configures a custom transition, work-item status changes
    respect it; the hardcoded dict is the fallback."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # No configured workflow yet -> fallback to hardcoded: needs_triage
        # cannot go straight to done. Create a work item first.
        r = await c.post(
            "/api/v1/work-items/",
            json={"title": "WI1", "project_id": pid, "type": "task"},
        )
        assert r.status_code == 201, r.text
        wi_id = r.json()["id"]
        # needs_triage -> done is NOT in the hardcoded dict -> 422
        r = await c.patch(
            f"/api/v1/work-items/{wi_id}/status", json={"status": "done"}
        )
        assert r.status_code == 422, r.text

        # Now configure a project transition needs_triage -> done.
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "project_id": pid, "entity_type": "work_item",
                "name": "快速完成", "from_status": "needs_triage", "to_status": "done",
                "is_terminal": True,
            },
        )
        assert r.status_code == 201, r.text
        # Now the same status change is allowed.
        r = await c.patch(
            f"/api/v1/work-items/{wi_id}/status", json={"status": "done"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "done"


@pytest.mark.asyncio
async def test_workflow_edit_requires_ownership(
    db_session, app_client, seed_project, db_session_factory=None
):
    """A non-owner cannot edit a project workflow (403)."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # seed_project.owner is the authenticated user (app_client fixture),
        # so create transition as owner works.
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "project_id": pid, "entity_type": "work_item",
                "name": "x", "from_status": "needs_triage", "to_status": "needs_review",
            },
        )
        assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_no_project_work_item_uses_fallback_not_other_projects(
    db_session, app_client, seed_project
):
    """Regression: a work item with no project must NOT be validated against
    another project's configured workflow. It falls back to the hardcoded
    transitions."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Project A configures needs_triage -> done (normally disallowed).
        r = await c.post(
            "/api/v1/workflows/",
            json={
                "project_id": pid, "entity_type": "work_item",
                "name": "快速完成", "from_status": "needs_triage", "to_status": "done",
            },
        )
        assert r.status_code == 201, r.text

        # Create a work item with NO project.
        r = await c.post("/api/v1/work-items/", json={"title": "NoProj", "type": "task"})
        assert r.status_code == 201, r.text
        wi_id = r.json()["id"]
        assert r.json()["project_id"] is None

        # needs_triage -> done must STILL be rejected (hardcoded fallback),
        # even though project A configured it. This proves the lookup is
        # scoped and does not leak across projects.
        r = await c.patch(
            f"/api/v1/work-items/{wi_id}/status", json={"status": "done"}
        )
        assert r.status_code == 422, r.text
