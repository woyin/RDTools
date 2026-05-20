"""Permissions and automations API tests."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_permission_matrix_returns_defaults(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.get(f"/api/v1/permissions/matrix?project_id={pid}")
        assert r.status_code == 200
        body = r.json()
        assert body["project_id"] == pid
        assert len(body["permissions"]) > 0
        assert body["roles"]
        assert body["resources"]
        assert body["actions"]


@pytest.mark.asyncio
async def test_automation_rule_create_and_get(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        # Create
        r = await c.post("/api/v1/automations/", json={
            "project_id": pid,
            "name": "Auto-test rule",
            "trigger": "test_failed",
            "action": "notify_owner",
        })
        assert r.status_code == 201
        aid = r.json()["id"]

        # List
        r = await c.get(f"/api/v1/automations/?project_id={pid}")
        assert r.status_code == 200
        assert any(a["id"] == aid for a in r.json())


@pytest.mark.asyncio
async def test_notification_channels_crud(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/notifications/channels", json={
            "project_id": pid,
            "name": "Inbox",
            "channel_type": "in_app",
        })
        assert r.status_code == 201
        chid = r.json()["id"]

        r = await c.get(f"/api/v1/notifications/channels?project_id={pid}")
        assert r.status_code == 200
        assert any(ch["id"] == chid for ch in r.json())


@pytest.mark.asyncio
async def test_git_repo_crud(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.post("/api/v1/repos/", json={
            "project_id": pid,
            "name": "main-repo",
            "url": "https://github.com/example/test.git",
        })
        assert r.status_code == 201
        rid = r.json()["id"]

        r = await c.get(f"/api/v1/repos/?project_id={pid}")
        assert r.status_code == 200
        assert any(repo["id"] == rid for repo in r.json())

        r = await c.get(f"/api/v1/repos/{rid}")
        assert r.status_code == 200
        assert r.json()["name"] == "main-repo"
