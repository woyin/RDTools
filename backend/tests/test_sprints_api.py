"""Sprints API tests: CRUD, sprint items, board."""

import uuid

import httpx
import pytest

from app.main import app
from app.core.deps import get_current_user
from app.models.user import User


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


@pytest.mark.asyncio
async def test_sprint_mutations_require_project_permissions(
    db_session, app_client, seed_project
):
    """Read/edit/delete endpoints must enforce the action they perform."""
    outsider = User(username="sprint-outsider", email="sprint-outsider@example.test")
    db_session.add(outsider)
    await db_session.flush()

    async with await _client(app_client) as owner_client:
        created = await owner_client.post(
            "/api/v1/sprints/",
            json={"project_id": str(seed_project.id), "name": "Protected sprint"},
        )
    sprint_id = created.json()["id"]
    app_client.dependency_overrides[get_current_user] = lambda: outsider

    try:
        async with await _client(app_client) as client:
            update = await client.put(
                f"/api/v1/sprints/{sprint_id}", json={"name": "tampered"}
            )
            delete = await client.delete(f"/api/v1/sprints/{sprint_id}")
    finally:
        app_client.dependency_overrides.clear()

    assert update.status_code == 403
    assert delete.status_code == 403
