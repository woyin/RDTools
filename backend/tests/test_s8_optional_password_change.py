"""S8: an administrator may create an account that must not change its
password, and the forced-change flow unlocks the rest of the API.

The fixtures override ``get_current_user``; both tests drop that override for the
calls that must exercise the real bearer-token guard."""

import uuid

import httpx
import pytest

from app.core.deps import get_current_user
from app.models.user import UserRole

PASSWORD = "Parity-S8-Start!42"
NEXT_PASSWORD = "Parity-S8-Next!43"


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.fixture
def make_admin(seed_user):
    seed_user.role = UserRole.admin.value
    return seed_user


async def _create_user(client, *, must_change):
    username = f"s8-{uuid.uuid4().hex[:8]}"
    payload = {
        "username": username,
        "email": f"{username}@example.com",
        "password": PASSWORD,
        "role": "developer",
    }
    if must_change is not None:
        payload["must_change_password"] = must_change
    response = await client.post("/api/v1/admin/users/", json=payload)
    assert response.status_code == 201, response.text
    return payload, response.json()


async def _login(client, username):
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_account_without_forced_change_is_usable_immediately(
    db_session, app_client, make_admin
):
    await db_session.flush()
    async with await _client(app_client) as c:
        payload, created = await _create_user(c, must_change=False)
        assert created["must_change_password"] is False

        body = await _login(c, payload["username"])
        assert body["must_change_password"] is False

        # Use the real bearer-token guard for the call that proves usability.
        app_client.dependency_overrides.pop(get_current_user, None)
        headers = {"Authorization": f"Bearer {body['access_token']}"}
        listed = await c.get("/api/v1/work-items/", headers=headers)
        assert listed.status_code == 200, listed.text


@pytest.mark.asyncio
async def test_forced_account_unlocks_after_password_change(
    db_session, app_client, make_admin
):
    await db_session.flush()
    async with await _client(app_client) as c:
        payload, created = await _create_user(c, must_change=None)
        assert created["must_change_password"] is True

        body = await _login(c, payload["username"])
        assert body["must_change_password"] is True
        token = body["access_token"]

        app_client.dependency_overrides.pop(get_current_user, None)
        headers = {"Authorization": f"Bearer {token}"}

        blocked = await c.get("/api/v1/work-items/", headers=headers)
        assert blocked.status_code == 403
        assert blocked.json()["detail"] == "必须先修改临时密码"

        me = await c.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["must_change_password"] is True

        wrong = await c.put(
            "/api/v1/auth/password",
            params={"current_password": "not-the-password", "new_password": NEXT_PASSWORD},
            headers=headers,
        )
        assert wrong.status_code == 401

        weak = await c.put(
            "/api/v1/auth/password",
            params={"current_password": PASSWORD, "new_password": "weak"},
            headers=headers,
        )
        assert weak.status_code == 422

        changed = await c.put(
            "/api/v1/auth/password",
            params={"current_password": PASSWORD, "new_password": NEXT_PASSWORD},
            headers=headers,
        )
        assert changed.status_code == 200, changed.text
        new_headers = {"Authorization": f"Bearer {changed.json()['access_token']}"}

        after = await c.get("/api/v1/auth/me", headers=new_headers)
        assert after.status_code == 200
        assert after.json()["must_change_password"] is False

        unlocked = await c.get("/api/v1/work-items/", headers=new_headers)
        assert unlocked.status_code == 200, unlocked.text

        # The pre-change token is invalid because auth_epoch moved.
        stale = await c.get("/api/v1/auth/me", headers=headers)
        assert stale.status_code == 401
