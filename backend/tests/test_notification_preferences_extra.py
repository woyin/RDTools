"""Extra notification-preferences router tests: cross-user 403s and 404s."""

import uuid

import httpx
import pytest

from app.models.notification_preference import NotificationPreference
from app.models.user import User


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _make_other_user(db_session) -> User:
    other = User(
        username=f"other-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(other)
    await db_session.flush()
    await db_session.refresh(other)
    return other


@pytest.mark.asyncio
async def test_create_preference_for_other_user_forbidden(db_session, app_client, seed_user):
    other = await _make_other_user(db_session)
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/notification-preferences/",
            json={"user_id": str(other.id), "event_type": "comment.added"},
        )
        assert r.status_code == 403
        assert r.json()["detail"] == "不能为其他用户创建通知偏好"


@pytest.mark.asyncio
async def test_update_preference_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.put(
            f"/api/v1/notification-preferences/{uuid.uuid4()}",
            json={"enabled": False},
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "通知偏好不存在"


@pytest.mark.asyncio
async def test_update_preference_of_other_user_forbidden(db_session, app_client, seed_user):
    other = await _make_other_user(db_session)
    pref = NotificationPreference(user_id=other.id, event_type="issue.created")
    db_session.add(pref)
    await db_session.flush()

    async with _client(app_client) as c:
        r = await c.put(
            f"/api/v1/notification-preferences/{pref.id}",
            json={"enabled": False},
        )
        assert r.status_code == 403
        assert r.json()["detail"] == "无权修改此通知偏好"


@pytest.mark.asyncio
async def test_delete_preference_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/notification-preferences/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "通知偏好不存在"


@pytest.mark.asyncio
async def test_delete_preference_of_other_user_forbidden(db_session, app_client, seed_user):
    other = await _make_other_user(db_session)
    pref = NotificationPreference(user_id=other.id, event_type="sprint.started")
    db_session.add(pref)
    await db_session.flush()

    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/notification-preferences/{pref.id}")
        assert r.status_code == 403
        assert r.json()["detail"] == "无权删除此通知偏好"
