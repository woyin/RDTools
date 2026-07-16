"""Administrator account lifecycle and session revocation tests."""

import httpx
import pytest

from app.core.deps import get_current_user
from app.core.security import create_access_token
from app.models.user import UserRole


@pytest.mark.asyncio
async def test_admin_create_update_and_self_lockout_guard(
    db_session, app_client, seed_user
):
    seed_user.role = UserRole.admin.value
    await db_session.flush()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as client:
        created = await client.post("/api/v1/admin/users/", json={
            "username": "newdeveloper",
            "email": "newdeveloper@example.com",
            "password": "TemporaryPassword!123",
            "role": "developer",
        })
        self_disable = await client.patch(
            f"/api/v1/admin/users/{seed_user.id}", json={"is_active": False}
        )
        listing = await client.get("/api/v1/admin/users/", params={"q": "newdeveloper"})

    assert created.status_code == 201, created.text
    assert created.json()["must_change_password"] is True
    assert self_disable.status_code == 409
    assert [item["username"] for item in listing.json()] == ["newdeveloper"]


@pytest.mark.asyncio
async def test_non_admin_cannot_manage_users(app_client):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as client:
        response = await client.get("/api/v1/admin/users/")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_password_reset_revokes_sessions_and_forces_change(
    db_session, app_client, seed_user
):
    from app.models.user import User

    seed_user.role = UserRole.admin.value
    target = User(
        username="resetuser",
        email="resetuser@example.com",
        hashed_password=None,
    )
    db_session.add(target)
    await db_session.flush()
    old_token = create_access_token({"sub": str(target.id), "ver": target.auth_epoch})

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as admin_client:
        reset = await admin_client.post(
            f"/api/v1/admin/users/{target.id}/reset-password",
            json={"new_password": "ResetPassword!123"},
        )
    assert reset.status_code == 204

    # Exercise real auth dependency instead of fixture user override.
    app_client.dependency_overrides.pop(get_current_user, None)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as client:
        revoked = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"}
        )
        login = await client.post("/api/v1/auth/login", json={
            "username": "resetuser", "password": "ResetPassword!123",
        })
        temporary_token = login.json()["access_token"]
        blocked = await client.get(
            "/api/v1/projects/", headers={"Authorization": f"Bearer {temporary_token}"}
        )
        me = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {temporary_token}"}
        )
        changed = await client.put(
            "/api/v1/auth/password",
            params={
                "current_password": "ResetPassword!123",
                "new_password": "PermanentPassword!456",
            },
            headers={"Authorization": f"Bearer {temporary_token}"},
        )
        new_token = changed.json()["access_token"]
        stale = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {temporary_token}"}
        )
        active = await client.get(
            "/api/v1/projects/", headers={"Authorization": f"Bearer {new_token}"}
        )

    assert revoked.status_code == 401
    assert login.status_code == 200
    assert login.json()["must_change_password"] is True
    assert blocked.status_code == 403
    assert me.status_code == 200 and me.json()["must_change_password"] is True
    assert changed.status_code == 200
    assert stale.status_code == 401
    assert active.status_code == 200
