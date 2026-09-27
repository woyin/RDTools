"""Integration management API tests."""

import uuid

import httpx
import pytest

from app.main import app


@pytest.fixture
def _client():
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_create_and_list_integration(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as c:
        r = await c.post("/api/v1/integrations/", json={
            "project_id": pid,
            "integration_type": "github",
            "name": "Test GitHub",
            "config": {"repo_url": "https://github.com/org/repo", "token": "abc123"},
        })
        assert r.status_code == 201, r.text
        data = r.json()
        assert data["name"] == "Test GitHub"
        assert data["integration_type"] == "github"
        assert data["enabled"] is True
        assert len(data["webhook_token"]) == 64
        int_id = data["id"]

        # List
        r = await c.get("/api/v1/integrations/", params={"project_id": pid})
        assert r.status_code == 200
        items = r.json()
        assert any(i["id"] == int_id for i in items)
        listed = next(i for i in items if i["id"] == int_id)
        assert "webhook_token" not in listed
        assert listed["config"]["token"] == "***"

        # Get
        r = await c.get(f"/api/v1/integrations/{int_id}")
        assert r.status_code == 200
        assert r.json()["name"] == "Test GitHub"

        # Update
        r = await c.put(f"/api/v1/integrations/{int_id}", json={
            "name": "Updated GitHub",
            "enabled": False,
        })
        assert r.status_code == 200
        assert r.json()["name"] == "Updated GitHub"
        assert r.json()["enabled"] is False

        # Sync
        r = await c.post(f"/api/v1/integrations/{int_id}/sync")
        assert r.status_code == 200
        assert r.json()["last_sync_at"] is not None

        # Events (should be empty)
        r = await c.get(f"/api/v1/integrations/{int_id}/events")
        assert r.status_code == 200
        assert r.json() == []

        # Delete
        r = await c.delete(f"/api/v1/integrations/{int_id}")
        assert r.status_code == 204

        # Confirm deleted
        r = await c.get(f"/api/v1/integrations/{int_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_webhook_receiver_validates_token(db_session, app_client, seed_project):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as c:
        # Create integration
        r = await c.post("/api/v1/integrations/", json={
            "project_id": str(seed_project.id),
            "integration_type": "generic_webhook",
            "name": "WH Test",
            "config": {},
        })
        assert r.status_code == 201
        data = r.json()
        int_id = data["id"]
        token = data["webhook_token"]

        # Valid token
        r = await c.post(
            f"/api/v1/integrations/webhooks/{int_id}/{token}",
            headers={"x-delivery-id": "token-validation-delivery"},
            json={"test": "payload"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "accepted"

        # Invalid token
        r = await c.post(
            f"/api/v1/integrations/webhooks/{int_id}/bad-token",
            json={"test": "payload"},
        )
        assert r.status_code == 403

        # Non-existent integration
        fake_id = str(uuid.uuid4())
        r = await c.post(
            f"/api/v1/integrations/webhooks/{fake_id}/{token}",
            json={"test": "payload"},
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_test_connection_endpoint(db_session, app_client, seed_project):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as c:
        r = await c.post("/api/v1/integrations/test-connection", json={
            "project_id": str(seed_project.id),
            "integration_type": "generic_webhook",
            "config": {},
        })
        assert r.status_code == 200
        data = r.json()
        assert data["success"] is True
