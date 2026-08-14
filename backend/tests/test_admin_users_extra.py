"""Extra coverage for app.admin_users.router: 404s, duplicate/weak-password
rejections, last-admin guard, updating other users, and role demotion."""

import uuid

import httpx
import pytest

from app.models.user import User, UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.fixture
def make_admin(seed_user):
    seed_user.role = UserRole.admin.value
    return seed_user


async def _create_user(client, **overrides):
    payload = {
        "username": f"user-{uuid.uuid4().hex[:8]}",
        "email": f"{uuid.uuid4().hex[:8]}@example.com",
        "password": "TemporaryPassword!123",
        "role": "developer",
    }
    payload.update(overrides)
    return await client.post("/api/v1/admin/users/", json=payload)


@pytest.mark.asyncio
async def test_update_missing_user_is_404(db_session, app_client, make_admin):
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.patch(f"/api/v1/admin/users/{uuid.uuid4()}", json={"full_name": "X"})
    assert r.status_code == 404
    assert r.json()["detail"] == "用户不存在"


@pytest.mark.asyncio
async def test_reset_password_missing_user_is_404(db_session, app_client, make_admin):
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/admin/users/{uuid.uuid4()}/reset-password",
            json={"new_password": "ResetPassword!123"},
        )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_create_duplicate_username_is_409(db_session, app_client, make_admin):
    await db_session.flush()
    async with await _client(app_client) as c:
        first = await _create_user(c, username="dupuser", email="dup1@example.com")
        assert first.status_code == 201, first.text
        duplicate = await _create_user(c, username="dupuser", email="dup2@example.com")
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "用户名或邮箱已存在"


@pytest.mark.asyncio
async def test_create_with_weak_password_is_422(db_session, app_client, make_admin):
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await _create_user(c, password="weak")
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_reset_password_rejects_weak_password(db_session, app_client, make_admin):
    await db_session.flush()
    target = User(
        username=f"target-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(target)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/admin/users/{target.id}/reset-password",
            json={"new_password": "weak"},
        )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_cannot_deactivate_last_active_admin(db_session, app_client, make_admin):
    admin = make_admin
    # The acting admin is inactive, so deactivating the only other active
    # admin would leave zero active admins.
    admin.is_active = False
    await db_session.flush()

    async with await _client(app_client) as c:
        created = await _create_user(c, role="admin")
        assert created.status_code == 201, created.text
        target_id = created.json()["id"]
        r = await c.patch(f"/api/v1/admin/users/{target_id}", json={"is_active": False})

    assert r.status_code == 409
    assert r.json()["detail"] == "不能禁用或降级最后一个管理员"


@pytest.mark.asyncio
async def test_update_other_user_fields_and_deactivate(db_session, app_client, make_admin):
    await db_session.flush()
    async with await _client(app_client) as c:
        created = await _create_user(c)
        assert created.status_code == 201, created.text
        target_id = created.json()["id"]

        renamed = await c.patch(
            f"/api/v1/admin/users/{target_id}", json={"full_name": "全新名字"}
        )
        deactivated = await c.patch(
            f"/api/v1/admin/users/{target_id}", json={"is_active": False}
        )
        listing = await c.get("/api/v1/admin/users/", params={"include_inactive": True})

    assert renamed.status_code == 200
    assert renamed.json()["full_name"] == "全新名字"
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert any(item["id"] == target_id for item in listing.json())


@pytest.mark.asyncio
async def test_demote_admin_when_another_active_admin_exists(
    db_session, app_client, make_admin
):
    await db_session.flush()
    async with await _client(app_client) as c:
        created = await _create_user(c, role="admin")
        assert created.status_code == 201, created.text
        target_id = created.json()["id"]
        demoted = await c.patch(
            f"/api/v1/admin/users/{target_id}", json={"role": "developer"}
        )
    assert demoted.status_code == 200, demoted.text
    assert demoted.json()["role"] == "developer"
