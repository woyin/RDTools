"""Auth API tests: register (via mock), login (rejection), me, microsoft."""

import pytest
import httpx

from app.main import app


@pytest.mark.asyncio
async def test_register_creates_user(
    db_session, app_client, seed_user, monkeypatch
):
    """Test register endpoint by mocking password hashing to avoid bcrypt compat issues."""
    from app.auth import router as auth_router

    def mock_get_password_hash(password: str) -> str:
        return f"mock_hash_of_{password}"

    monkeypatch.setattr(
        "app.auth.router.get_password_hash", mock_get_password_hash
    )

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/auth/register",
            json={
                "username": "newuser",
                "email": "new@example.test",
                "password": "Secret123!",
                "full_name": "New User",
            },
        )
    assert resp.status_code == 201
    body = resp.json()
    assert body["username"] == "newuser"
    assert body["email"] == "new@example.test"
    assert "id" in body


@pytest.mark.asyncio
async def test_register_rejects_duplicate_username(
    db_session, app_client, seed_user
):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/auth/register",
            json={
                "username": seed_user.username,
                "email": "other@example.test",
                "password": "Secret123!",
            },
        )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_me_returns_current_user(
    db_session, app_client, seed_user
):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 200
    assert resp.json()["id"] == str(seed_user.id)


@pytest.mark.asyncio
async def test_microsoft_login_returns_auth_url(app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/api/v1/auth/microsoft/login")
    assert resp.status_code == 200
    assert "auth_url" in resp.json()


@pytest.mark.asyncio
async def test_login_rejects_nonexistent_user(db_session, app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": "ghost", "password": "nopassword"},
        )
    assert resp.status_code == 401
