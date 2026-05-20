"""Dashboards API tests: CRUD for dashboards and widgets."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_dashboard_crud(db_session, app_client):
    async with await _client(app_client) as c:
        # Create dashboard
        r = await c.post("/api/v1/dashboards/", json={
            "name": "My Dashboard",
        })
        assert r.status_code == 201
        dash_id = r.json()["id"]
        assert r.json()["name"] == "My Dashboard"

        # List dashboards
        r = await c.get("/api/v1/dashboards/")
        assert r.status_code == 200
        assert any(d["id"] == dash_id for d in r.json())

        # Get dashboard
        r = await c.get(f"/api/v1/dashboards/{dash_id}")
        assert r.status_code == 200
        assert r.json()["name"] == "My Dashboard"

        # Update dashboard
        r = await c.put(f"/api/v1/dashboards/{dash_id}", json={
            "name": "Updated Dashboard",
        })
        assert r.status_code == 200
        assert r.json()["name"] == "Updated Dashboard"

        # Delete dashboard
        r = await c.delete(f"/api/v1/dashboards/{dash_id}")
        assert r.status_code == 204

        # Verify deleted
        r = await c.get(f"/api/v1/dashboards/{dash_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_widget_crud(db_session, app_client):
    async with await _client(app_client) as c:
        # Create dashboard
        r = await c.post("/api/v1/dashboards/", json={
            "name": "Widget Test Dashboard",
        })
        dash_id = r.json()["id"]

        # Add widget
        r = await c.post(f"/api/v1/dashboards/{dash_id}/widgets", json={
            "widget_type": "chart_line",
            "title": "My Chart",
        })
        assert r.status_code == 201
        widget_id = r.json()["id"]
        assert r.json()["title"] == "My Chart"

        # List widgets
        r = await c.get(f"/api/v1/dashboards/{dash_id}/widgets")
        assert r.status_code == 200
        assert any(w["id"] == widget_id for w in r.json())

        # Update widget
        r = await c.put(f"/api/v1/dashboards/{dash_id}/widgets/{widget_id}", json={
            "title": "Updated Chart",
            "width": 6,
        })
        assert r.status_code == 200
        assert r.json()["title"] == "Updated Chart"
        assert r.json()["width"] == 6

        # Get widget data
        r = await c.get(f"/api/v1/dashboards/{dash_id}/widgets/{widget_id}/data")
        assert r.status_code == 200
        assert r.json()["widget_id"] == widget_id

        # Delete widget
        r = await c.delete(f"/api/v1/dashboards/{dash_id}/widgets/{widget_id}")
        assert r.status_code == 204

        # Verify widget gone
        r = await c.get(f"/api/v1/dashboards/{dash_id}/widgets")
        assert r.status_code == 200
        assert not any(w["id"] == widget_id for w in r.json())


@pytest.mark.asyncio
async def test_dashboard_with_project_filter(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create dashboard with project
        r = await c.post("/api/v1/dashboards/", json={
            "name": "Project Dashboard",
            "project_id": pid,
        })
        assert r.status_code == 201

        # Filter by project
        r = await c.get(f"/api/v1/dashboards/?project_id={pid}")
        assert r.status_code == 200
        assert len(r.json()) >= 1
        assert all(d["project_id"] == pid for d in r.json())


@pytest.mark.asyncio
async def test_dashboard_nonexistent(db_session, app_client):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.get(f"/api/v1/dashboards/{fake_id}")
        assert r.status_code == 404
