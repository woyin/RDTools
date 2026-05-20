"""Testing (test cases) API tests: CRUD, by-requirement, by-work-item."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_test_case_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/test-cases/", json={
            "project_id": pid,
            "title": "Login validation",
            "priority": "high",
            "type": "functional",
        })
        assert r.status_code == 201
        tcid = r.json()["id"]

        r = await c.get(f"/api/v1/test-cases/?project_id={pid}")
        assert r.status_code == 200
        assert any(tc["id"] == tcid for tc in r.json())

        r = await c.get(f"/api/v1/test-cases/{tcid}")
        assert r.status_code == 200
        assert r.json()["title"] == "Login validation"

        r = await c.put(f"/api/v1/test-cases/{tcid}", json={
            "status": "passed", "steps": "Step 1, Step 2",
        })
        assert r.status_code == 200
        assert r.json()["status"] == "passed"


@pytest.mark.asyncio
async def test_test_case_by_work_item(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create a work item first
        r = await c.post("/api/v1/work-items/", json={
            "title": "WI for test case", "project_id": pid,
        })
        wiid = r.json()["id"]

        r = await c.post("/api/v1/test-cases/", json={
            "project_id": pid,
            "work_item_id": wiid,
            "title": "TC linked to work item",
        })
        assert r.status_code == 201

        r = await c.get(f"/api/v1/test-cases/by-work-item/{wiid}")
        assert r.status_code == 200
        assert len(r.json()) >= 1


@pytest.mark.asyncio
async def test_test_case_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/test-cases/", json={
            "project_id": pid,
            "title": "To Delete",
        })
        tcid = r.json()["id"]

        r = await c.delete(f"/api/v1/test-cases/{tcid}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/test-cases/{tcid}")
        assert r.status_code == 404
