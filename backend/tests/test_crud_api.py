"""CRUD API tests for projects, portfolios, teams, requirements, issues,
releases, sprints, test_runs, approvals, comments, activity."""

import uuid

import httpx
import pytest



# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


# ---------------------------------------------------------------------------
# Portfolios
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_portfolio_crud(db_session, app_client, seed_user):
    seed_user.role = "admin"
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/portfolios/", json={"name": "Core", "key": "CORE"})
        assert r.status_code == 201
        pid = r.json()["id"]

        r = await c.get("/api/v1/portfolios/")
        assert r.status_code == 200
        assert any(p["id"] == pid for p in r.json())

        r = await c.get(f"/api/v1/portfolios/{pid}")
        assert r.status_code == 200
        assert r.json()["name"] == "Core"

        r = await c.put(f"/api/v1/portfolios/{pid}", json={"status": "archived"})
        assert r.status_code == 200
        assert r.json()["status"] == "archived"


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_project_crud(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/projects/", json={
            "name": "My Project", "key": f"P{uuid.uuid4().hex[:4].upper()}"
        })
        assert r.status_code == 201
        pid = r.json()["id"]

        r = await c.get("/api/v1/projects/")
        assert r.status_code == 200
        assert any(p["id"] == pid for p in r.json())

        r = await c.put(f"/api/v1/projects/{pid}", json={"description": "updated"})
        assert r.status_code == 200
        assert r.json()["description"] == "updated"


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_team_crud(db_session, app_client, seed_user):
    seed_user.role = "admin"
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/teams/", json={"name": "Platform", "key": "PLAT"})
        assert r.status_code == 201
        tid = r.json()["id"]

        r = await c.get("/api/v1/teams/")
        assert r.status_code == 200
        assert any(t["id"] == tid for t in r.json())

        r = await c.put(f"/api/v1/teams/{tid}", json={"status": "archived"})
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# Requirements
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_requirement_create_and_list(db_session, app_client, seed_project):
    # JR-M08: requirements are requirement-kind work items; the old
    # /requirements CRUD answers 410 (covered in test_requirements_extra.py).
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/work-items", json={
            "title": "Req 1", "project_id": pid,
            "type": "story", "requirement_kind": "functional",
        })
        assert r.status_code in (200, 201), r.text
        rid = r.json()["id"]
        assert r.json()["requirement_kind"] == "functional"

        r = await c.get(f"/api/v1/work-items?project_id={pid}")
        assert r.status_code == 200
        assert any(item["id"] == rid for item in r.json())


# ---------------------------------------------------------------------------
# Issues (retired in JR-M06 — defects are bug-type work items; the full
# 410-stub matrix lives in test_issues_api.py, so here we only pin that the
# generic CRUD surface is gone rather than silently serving old semantics)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_issue_crud_is_retired(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/issues/", json={
            "project_id": pid,
            "summary": "Bug found",
            "issue_type": "bug",
            "priority": "high",
            "severity": "major",
        })
        assert r.status_code == 410

        r = await c.get(f"/api/v1/issues/?project_id={pid}")
        assert r.status_code == 410

        r = await c.put("/api/v1/issues/00000000-0000-0000-0000-000000000000", json={"status": "in_progress"})
        assert r.status_code == 410


# ---------------------------------------------------------------------------
# Releases
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_release_crud(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/releases/", json={
            "project_id": pid, "name": "v1.0", "version": "1.0.0",
        })
        assert r.status_code == 201
        rid = r.json()["id"]

        r = await c.get(f"/api/v1/releases/?project_id={pid}")
        assert r.status_code == 200
        assert any(rel["id"] == rid for rel in r.json())


# ---------------------------------------------------------------------------
# Sprints
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_sprint_crud(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Sprint 1",
        })
        assert r.status_code == 201
        sid = r.json()["id"]

        r = await c.get(f"/api/v1/sprints/?project_id={pid}")
        assert r.status_code == 200
        assert any(s["id"] == sid for s in r.json())


# ---------------------------------------------------------------------------
# Test Runs
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_test_run_crud(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/test-runs/", json={
            "project_id": pid, "name": "Run 1",
        })
        assert r.status_code == 201
        trid = r.json()["id"]

        r = await c.get(f"/api/v1/test-runs/?project_id={pid}")
        assert r.status_code == 200
        assert any(t["id"] == trid for t in r.json())


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_approval_crud(db_session, app_client, seed_project, seed_user):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/approvals/", json={
            "project_id": pid,
            "title": "Approve release",
            "entity_type": "custom",
        })
        assert r.status_code == 201
        aid = r.json()["id"]

        r = await c.get(f"/api/v1/approvals/?project_id={pid}")
        assert r.status_code == 200
        assert any(a["id"] == aid for a in r.json())

        r = await c.get(f"/api/v1/approvals/{aid}")
        assert r.status_code == 200
        assert r.json()["title"] == "Approve release"


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_comment_create_and_list(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        entity_id = str(seed_project.id)
        r = await c.post(
            f"/api/v1/comments/?entity_type=project&entity_id={entity_id}",
            json={"content": "Nice project"},
        )
        assert r.status_code == 201

        r = await c.get(
            f"/api/v1/comments/?entity_type=project&entity_id={entity_id}"
        )
        assert r.status_code == 200
        assert len(r.json()) >= 1
        assert r.json()[0]["content"] == "Nice project"


# ---------------------------------------------------------------------------
# Activity
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_activity_list(db_session, app_client, seed_user, seed_project):
    from app.activity.service import log_activity

    await log_activity(
        db_session, seed_user.id, "create", "project", seed_project.id, "Test",
        project_id=seed_project.id,
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/activities/", params={"project_id": str(seed_project.id)})
        assert r.status_code == 200
        assert len(r.json()) >= 1
