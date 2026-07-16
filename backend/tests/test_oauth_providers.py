"""OAuth provider tests: helper functions and callback endpoints."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.auth.oauth_helpers import (
    exchange_code_for_token,
    fetch_user_profile,
    generate_jwt_for_user,
    match_or_create_user,
)
from app.core.security import verify_token
from app.main import app
from app.models.user import User


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_match_existing_user(db_session, seed_user):
    user = await match_or_create_user(
        db_session,
        email=seed_user.email,
        username="new_name",
        provider="microsoft",
    )
    assert user.id == seed_user.id


@pytest.mark.asyncio
async def test_create_new_user(db_session):
    email = f"{uuid.uuid4().hex[:8]}@oauth.test"
    user = await match_or_create_user(
        db_session,
        email=email,
        username="oauth_user",
        provider="github",
    )
    assert user.email == email
    assert user.username == "oauth_user"
    assert user.external_id is not None
    assert user.external_id.startswith("github:")


@pytest.mark.asyncio
async def test_generate_jwt_for_user(db_session, seed_user):
    token = generate_jwt_for_user(seed_user)
    token_data = verify_token(token)
    assert token_data.sub == str(seed_user.id)


@pytest.mark.asyncio
async def test_exchange_code_for_token():
    mock_response = MagicMock()
    mock_response.json.return_value = {"access_token": "test-token-123"}
    mock_response.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_response

    async def _mock_async_context(*args, **kwargs):
        return mock_client

    mock_ctx = AsyncMock()
    mock_ctx.__aenter__ = _mock_async_context
    mock_ctx.__aexit__ = AsyncMock(return_value=False)

    with (
        patch("app.auth.oauth_helpers.httpx.AsyncClient", return_value=mock_ctx),
        patch("app.auth.oauth_helpers.validate_outbound_url", new_callable=AsyncMock),
    ):
        token = await exchange_code_for_token(
            code="abc",
            redirect_uri="http://localhost/callback",
            token_url="https://provider/token",
            client_id="id",
            client_secret="secret",
        )
        assert token == "test-token-123"


@pytest.mark.asyncio
async def test_fetch_user_profile():
    mock_response = MagicMock()
    mock_response.json.return_value = {"email": "user@provider.com", "name": "Test User"}
    mock_response.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_response

    async def _mock_async_context(*args, **kwargs):
        return mock_client

    mock_ctx = AsyncMock()
    mock_ctx.__aenter__ = _mock_async_context
    mock_ctx.__aexit__ = AsyncMock(return_value=False)

    with (
        patch("app.auth.oauth_helpers.httpx.AsyncClient", return_value=mock_ctx),
        patch("app.auth.oauth_helpers.validate_outbound_url", new_callable=AsyncMock),
    ):
        profile = await fetch_user_profile("token", "https://provider/me")
        assert profile["email"] == "user@provider.com"


@pytest.mark.asyncio
async def test_microsoft_callback_returns_502_on_failure(db_session, app_client, seed_user):
    with patch(
        "app.auth.router.exchange_code_for_token",
        new_callable=AsyncMock,
        side_effect=Exception("network error"),
    ):
        async with await _client(app_client) as c:
            r = await c.get("/api/v1/auth/microsoft/callback?code=bad-code")
            assert r.status_code == 502


@pytest.mark.asyncio
async def test_github_callback_returns_501_when_unconfigured(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.get("/api/v1/auth/oauth/github/callback?code=some-code")
        assert r.status_code == 501


@pytest.mark.asyncio
async def test_oidc_callback_returns_501_when_unconfigured(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/auth/oauth/oidc/callback?code=some-code")
        assert r.status_code == 501


@pytest.mark.asyncio
async def test_microsoft_callback_success(db_session, app_client, seed_user):
    mock_profile = {
        "mail": "newuser@microsoft.com",
        "displayName": "MS User",
    }

    with (
        patch(
            "app.auth.router.exchange_code_for_token",
            new_callable=AsyncMock,
            return_value="ms-access-token",
        ),
        patch(
            "app.auth.router.fetch_user_profile",
            new_callable=AsyncMock,
            return_value=mock_profile,
        ),
    ):
        async with await _client(app_client) as c:
            r = await c.get("/api/v1/auth/microsoft/callback?code=valid-code")
            assert r.status_code == 200
            data = r.json()
            assert "access_token" in data
            assert data["user"]["email"] == "newuser@microsoft.com"


@pytest.mark.asyncio
async def test_oauth_helpers_reject_private_endpoints():
    with pytest.raises(ValueError):
        await exchange_code_for_token(
            code="x", redirect_uri="", token_url="http://127.0.0.1/token",
            client_id="id", client_secret="secret",
        )
    with pytest.raises(ValueError):
        await fetch_user_profile("token", "http://169.254.169.254/latest/meta-data")
