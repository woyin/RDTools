"""Issues API extended tests: get by id, delete."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_issue_get_and_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/issues/", json={
            "project_id": pid,
            "summary": "Another bug",
            "issue_type": "bug",
            "priority": "medium",
        })
        iid = r.json()["id"]

        r = await c.get(f"/api/v1/issues/{iid}")
        assert r.status_code == 200
        assert r.json()["summary"] == "Another bug"

        r = await c.delete(f"/api/v1/issues/{iid}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/issues/{iid}")
        assert r.status_code == 404
