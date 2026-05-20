"""Processes API tests: CRUD, templates, stages."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_process_create_and_list(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/processes/", json={
            "project_id": pid,
            "name": "Scrum Process",
            "methodology": "scrum",
            "stages": [
                {"name": "Backlog", "stage_type": "backlog", "sort_order": 10},
                {"name": "Dev", "stage_type": "development", "sort_order": 20},
            ],
        })
        assert r.status_code == 201
        proc_id = r.json()["id"]
        assert len(r.json()["stages"]) == 2

        r = await c.get(f"/api/v1/processes/?project_id={pid}")
        assert r.status_code == 200
        assert any(p["id"] == proc_id for p in r.json())


@pytest.mark.asyncio
async def test_process_from_template(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/processes/from-template", json={
            "project_id": pid,
            "methodology": "kanban",
        })
        assert r.status_code == 201
        assert "kanban" in r.json()["methodology"]
        assert len(r.json()["stages"]) == 5


@pytest.mark.asyncio
async def test_process_get_and_update(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/processes/", json={
            "project_id": pid,
            "name": "Waterfall",
            "methodology": "waterfall",
            "stages": [],
        })
        proc_id = r.json()["id"]

        r = await c.get(f"/api/v1/processes/{proc_id}")
        assert r.status_code == 200
        assert r.json()["name"] == "Waterfall"

        # Update with a valid status enum value
        r = await c.put(f"/api/v1/processes/{proc_id}", json={"status": "archived"})
        assert r.status_code == 200
        assert r.json()["status"] == "archived"


@pytest.mark.asyncio
async def test_process_stage_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/processes/", json={
            "project_id": pid,
            "name": "With Stages",
            "methodology": "hybrid",
            "stages": [],
        })
        proc_id = r.json()["id"]

        # Add stage
        r = await c.post(f"/api/v1/processes/{proc_id}/stages", json={
            "name": "Design", "stage_type": "design", "sort_order": 10,
        })
        assert r.status_code == 201
        stage_id = r.json()["id"]

        # Update stage
        r = await c.put(f"/api/v1/processes/{proc_id}/stages/{stage_id}", json={
            "name": "Detailed Design",
        })
        assert r.status_code == 200
        assert r.json()["name"] == "Detailed Design"


@pytest.mark.asyncio
async def test_process_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/processes/", json={
            "project_id": pid,
            "name": "To Delete",
            "methodology": "scrum",
            "stages": [],
        })
        proc_id = r.json()["id"]

        r = await c.delete(f"/api/v1/processes/{proc_id}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/processes/{proc_id}")
        assert r.status_code == 404
