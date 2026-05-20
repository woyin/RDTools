"""Releases API extended tests: get by id, update, delete, items."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_release_get_update_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/releases/", json={
            "project_id": pid, "name": "v2.0", "version": "2.0.0",
        })
        rid = r.json()["id"]

        r = await c.get(f"/api/v1/releases/{rid}")
        assert r.status_code == 200
        assert r.json()["name"] == "v2.0"

        r = await c.put(f"/api/v1/releases/{rid}", json={
            "description": "Big release",
        })
        assert r.status_code == 200
        assert r.json()["description"] == "Big release"

        r = await c.delete(f"/api/v1/releases/{rid}")
        assert r.status_code == 204
