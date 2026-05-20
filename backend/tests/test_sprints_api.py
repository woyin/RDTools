"""Sprints API tests: CRUD, sprint items, board."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_sprint_items_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create sprint
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Sprint A",
        })
        sid = r.json()["id"]

        # Add item
        r = await c.post(f"/api/v1/sprints/{sid}/items", json={
            "work_item_id": str(uuid.uuid4()),
            "item_type": "requirement",
            "title": "Sprint task",
        })
        assert r.status_code == 201
        item_id = r.json()["id"]

        # List items
        r = await c.get(f"/api/v1/sprints/{sid}/items")
        assert r.status_code == 200
        assert any(i["id"] == item_id for i in r.json())

        # Update item
        r = await c.put(f"/api/v1/sprints/{sid}/items/{item_id}", json={
            "status": "in_progress",
        })
        assert r.status_code == 200
        assert r.json()["status"] == "in_progress"


@pytest.mark.asyncio
async def test_sprint_board(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "Board Sprint",
        })
        sid = r.json()["id"]

        r = await c.get(f"/api/v1/sprints/{sid}/board")
        assert r.status_code == 200
        assert "board" in r.json()


@pytest.mark.asyncio
async def test_sprint_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/sprints/", json={
            "project_id": pid, "name": "To Delete",
        })
        sid = r.json()["id"]

        r = await c.delete(f"/api/v1/sprints/{sid}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/sprints/{sid}")
        assert r.status_code == 404
