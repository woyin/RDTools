"""Sprint reports API tests: burndown, burnup, velocity, cumulative flow."""

import uuid
from datetime import date, timedelta

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_burndown_report(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create sprint with dates
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid,
            "name": "Burndown Sprint",
            "start_date": str(date.today()),
            "end_date": str(date.today() + timedelta(days=14)),
        })
        assert r.status_code == 201
        sprint_id = r.json()["id"]

        # Get burndown
        r = await c.get(f"/api/v1/sprints/{sprint_id}/burndown")
        assert r.status_code == 200
        data = r.json()
        assert data["sprint_id"] == sprint_id
        assert "ideal_line" in data
        assert "actual_line" in data


@pytest.mark.asyncio
async def test_burnup_report(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid,
            "name": "Burnup Sprint",
        })
        sprint_id = r.json()["id"]

        r = await c.get(f"/api/v1/sprints/{sprint_id}/burnup")
        assert r.status_code == 200
        data = r.json()
        assert data["sprint_id"] == sprint_id
        assert "scope_line" in data
        assert "completed_line" in data


@pytest.mark.asyncio
async def test_velocity_report(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/sprints/projects/{pid}/velocity?limit=5")
        assert r.status_code == 200
        data = r.json()
        assert data["project_id"] == pid
        assert "sprints" in data
        assert "average_velocity" in data


@pytest.mark.asyncio
async def test_cumulative_flow_report(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid,
            "name": "CF Sprint",
        })
        sprint_id = r.json()["id"]

        r = await c.get(f"/api/v1/sprints/{sprint_id}/cumulative-flow")
        assert r.status_code == 200
        data = r.json()
        assert data["sprint_id"] == sprint_id
        assert "data_points" in data


@pytest.mark.asyncio
async def test_burndown_nonexistent_sprint(db_session, app_client):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.get(f"/api/v1/sprints/{fake_id}/burndown")
        assert r.status_code == 404
