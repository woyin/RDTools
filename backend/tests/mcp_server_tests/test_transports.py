"""Tests for MCP transport middleware."""

from contextlib import asynccontextmanager

import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient


def _settings(require_auth: bool):
    class Settings:
        class mcp:
            class auth:
                pass

    Settings.mcp.auth.require_auth = require_auth
    return Settings()


def test_auth_middleware_returns_401_without_bearer_token(monkeypatch):
    from mcp_server import transports
    from mcp_server.transports import AuthMiddleware

    async def endpoint(request):
        return JSONResponse({"ok": True})

    monkeypatch.setattr(transports, "get_mcp_settings", lambda: _settings(True))
    app = Starlette(routes=[Route("/mcp", endpoint, methods=["POST"])])
    app.add_middleware(AuthMiddleware)

    response = TestClient(app).post("/mcp")

    assert response.status_code == 401
    assert response.json() == {"error": "Unauthorized"}


@pytest.mark.asyncio
async def test_auth_middleware_authenticates_bearer_token(monkeypatch, seed_user):
    from mcp_server import transports
    from mcp_server.session import get_current_user
    from mcp_server.transports import AuthMiddleware

    async def endpoint(request):
        return JSONResponse({"user_id": str(get_current_user().id)})

    @asynccontextmanager
    async def fake_db_session():
        yield object()

    async def fake_authenticate_request(db, token):
        assert token == "valid-token"
        return seed_user, None

    monkeypatch.setattr(transports, "get_mcp_settings", lambda: _settings(True))
    monkeypatch.setattr(transports, "get_db_session", fake_db_session)
    monkeypatch.setattr(transports, "authenticate_request", fake_authenticate_request)

    app = Starlette(routes=[Route("/mcp", endpoint, methods=["POST"])])
    app.add_middleware(AuthMiddleware)

    response = TestClient(app).post(
        "/mcp", headers={"Authorization": "Bearer valid-token"}
    )

    assert response.status_code == 200
    assert response.json() == {"user_id": str(seed_user.id)}
