"""Production registration and administrator bootstrap tests."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app import cli
from app.auth import router as auth_router
from app.models.user import User, UserRole


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


@pytest.mark.asyncio
async def test_create_admin_cli(db_session, monkeypatch):
    passwords = iter(["StrongAdminPassword!123", "StrongAdminPassword!123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(passwords))
    monkeypatch.setattr(cli, "async_session", lambda: _SessionContext(db_session))

    result = await cli.create_admin("admin", "admin@example.com")
    user = await db_session.scalar(select(User).where(User.username == "admin"))
    assert result == 0
    assert user is not None
    assert user.role == UserRole.admin.value
    assert user.hashed_password != "StrongAdminPassword!123"


@pytest.mark.asyncio
async def test_public_registration_can_be_disabled(app_client, monkeypatch):
    monkeypatch.setattr(auth_router.settings.auth, "allow_registration", False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as client:
        response = await client.post("/api/v1/auth/register", json={
            "username": "blocked",
            "email": "blocked@example.com",
            "password": "StrongPassword!123",
        })
    assert response.status_code == 403
    assert "公开注册已关闭" in response.json()["detail"]
