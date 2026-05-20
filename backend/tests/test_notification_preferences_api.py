"""Notification preferences API tests: CRUD and event types."""

import uuid

import httpx
import pytest

from app.main import app
from app.models.user import UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_list_event_types(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.get("/api/v1/notification-preferences/events")
        assert r.status_code == 200
        assert "work_item.created" in r.json()


@pytest.mark.asyncio
async def test_create_preference(db_session, app_client, seed_user):
    uid = str(seed_user.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/notification-preferences/",
            json={
                "user_id": uid,
                "event_type": "work_item.created",
                "channels": "in_app",
                "enabled": True,
            },
        )
        assert r.status_code == 201
        data = r.json()
        assert data["event_type"] == "work_item.created"
        assert data["channels"] == "in_app"
        assert data["enabled"] is True


@pytest.mark.asyncio
async def test_list_preferences(db_session, app_client, seed_user):
    uid = str(seed_user.id)
    async with await _client(app_client) as c:
        # Create two preferences
        for event in ["work_item.created", "comment.added"]:
            await c.post(
                "/api/v1/notification-preferences/",
                json={
                    "user_id": uid,
                    "event_type": event,
                    "channels": "in_app",
                    "enabled": True,
                },
            )

        r = await c.get(f"/api/v1/notification-preferences/?user_id={uid}")
        assert r.status_code == 200
        assert len(r.json()) == 2


@pytest.mark.asyncio
async def test_update_preference(db_session, app_client, seed_user):
    uid = str(seed_user.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/notification-preferences/",
            json={
                "user_id": uid,
                "event_type": "issue.created",
                "channels": "in_app",
                "enabled": True,
            },
        )
        pref_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/notification-preferences/{pref_id}",
            json={"channels": "in_app,email", "enabled": False},
        )
        assert r.status_code == 200
        assert r.json()["channels"] == "in_app,email"
        assert r.json()["enabled"] is False


@pytest.mark.asyncio
async def test_delete_preference(db_session, app_client, seed_user):
    uid = str(seed_user.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/notification-preferences/",
            json={
                "user_id": uid,
                "event_type": "release.published",
                "channels": "in_app",
                "enabled": True,
            },
        )
        pref_id = r.json()["id"]

        r = await c.delete(f"/api/v1/notification-preferences/{pref_id}")
        assert r.status_code == 204

        # Verify it's gone
        r = await c.get(f"/api/v1/notification-preferences/?user_id={uid}")
        assert not any(p["id"] == pref_id for p in r.json())
