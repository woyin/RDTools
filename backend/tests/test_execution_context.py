"""Tests for the per-request execution context (A04)."""

import asyncio
import uuid

import pytest

from app.core.actor import ActorType
from app.core.execution_context import (
    ExecutionContext,
    ExecutionScopes,
    MalformedScopeError,
    get_execution_context,
    parse_scope_list,
    require_execution_context,
    reset_execution_context,
    set_execution_context,
)


class _FakeUser:
    def __init__(self, actor_type: str = "human"):
        self.id = uuid.uuid4()
        self.actor_type = actor_type


# --- scope parsing ---------------------------------------------------------


def test_parse_scope_list_accepts_json_list_of_strings():
    assert parse_scope_list('["a","b"]') == ("a", "b")


def test_parse_scope_list_empty_and_none_are_unrestricted():
    assert parse_scope_list(None) == ()
    assert parse_scope_list("") == ()
    assert parse_scope_list("[]") == ()


@pytest.mark.parametrize(
    "raw",
    ["not-json", '{"a": 1}', '["a", 1]', '"scalar"', "[] trailing"],
)
def test_parse_scope_list_rejects_malformed(raw):
    with pytest.raises(MalformedScopeError):
        parse_scope_list(raw)


def test_execution_scopes_empty_means_no_additional_restriction():
    scopes = ExecutionScopes()
    assert not scopes.restricts_projects()
    assert ExecutionScopes.from_lists([], []) == scopes


# --- context construction --------------------------------------------------


def test_context_from_authentication_maps_identity_and_scopes():
    user = _FakeUser("agent")
    context = ExecutionContext.from_authentication(
        user,
        entrypoint="mcp",
        scopes={"projects": ["p1", "p2"], "entities": ["tools:read"]},
    )
    assert context.user_id == user.id
    assert context.actor_type is ActorType.agent
    assert context.entrypoint == "mcp"
    assert context.scopes.projects == frozenset({"p1", "p2"})
    assert context.scopes.entities == frozenset({"tools:read"})


def test_context_without_scopes_is_unrestricted():
    context = ExecutionContext.from_authentication(_FakeUser(), entrypoint="http")
    assert context.scopes == ExecutionScopes.unrestricted()


def test_context_is_immutable():
    context = ExecutionContext.from_authentication(_FakeUser(), entrypoint="http")
    with pytest.raises(Exception):
        context.user_id = uuid.uuid4()


# --- contextvar plumbing ---------------------------------------------------


def test_require_execution_context_rejects_when_absent():
    assert get_execution_context() is None
    with pytest.raises(PermissionError):
        require_execution_context()


def test_token_reset_restores_previous_context():
    first = ExecutionContext.from_authentication(_FakeUser(), entrypoint="http")
    second = ExecutionContext.from_authentication(_FakeUser(), entrypoint="mcp")

    token = set_execution_context(first)
    assert require_execution_context() is first
    inner = set_execution_context(second)
    assert require_execution_context() is second
    reset_execution_context(inner)
    assert require_execution_context() is first
    reset_execution_context(token)
    assert get_execution_context() is None


def test_concurrent_requests_do_not_cross_identities():
    async def handler(name: str) -> str:
        context = ExecutionContext.from_authentication(
            _FakeUser(), entrypoint=name
        )
        token = set_execution_context(context)
        try:
            # Yield control so the other task runs while this context is set.
            await asyncio.sleep(0.01)
            seen = require_execution_context()
            return seen.entrypoint
        finally:
            reset_execution_context(token)

    async def run() -> list[str]:
        return await asyncio.gather(handler("http"), handler("mcp"))

    assert asyncio.run(run()) == ["http", "mcp"]


# --- MCP auth integration ----------------------------------------------------


@pytest.mark.asyncio
async def test_api_key_with_malformed_scope_is_rejected(db_session, seed_user):
    from app.models.api_key import ApiKey
    from mcp_server.auth import generate_api_key, authenticate_request

    raw, hashed, prefix = generate_api_key()
    key = ApiKey(
        name="Broken Scope",
        key_hash=hashed,
        key_prefix=prefix,
        user_id=seed_user.id,
        scope_projects="not-json",
        scope_entities="[]",
    )
    db_session.add(key)
    await db_session.flush()

    user, scopes = await authenticate_request(db_session, raw)
    assert user is None
    assert scopes is None


@pytest.mark.asyncio
async def test_revoked_api_key_cannot_start_new_operations(db_session, seed_user):
    from app.models.api_key import ApiKey
    from mcp_server.auth import generate_api_key, authenticate_request

    raw, hashed, prefix = generate_api_key()
    key = ApiKey(
        name="Revoked",
        key_hash=hashed,
        key_prefix=prefix,
        user_id=seed_user.id,
        scope_projects="[]",
        scope_entities="[]",
        is_active=False,
    )
    db_session.add(key)
    await db_session.flush()

    user, scopes = await authenticate_request(db_session, raw)
    assert user is None
    assert scopes is None


@pytest.mark.asyncio
async def test_empty_scope_key_authenticates_with_no_additional_restriction(
    db_session, seed_user
):
    from app.models.api_key import ApiKey
    from mcp_server.auth import generate_api_key, authenticate_request

    raw, hashed, prefix = generate_api_key()
    key = ApiKey(
        name="Unscoped",
        key_hash=hashed,
        key_prefix=prefix,
        user_id=seed_user.id,
    )
    db_session.add(key)
    await db_session.flush()

    user, scopes = await authenticate_request(db_session, raw)
    assert user is not None
    assert scopes == {"projects": [], "entities": []}


# --- MCP middleware sets and resets the context ------------------------------


def test_mcp_middleware_builds_context_and_resets_it_after_request(monkeypatch):
    from contextlib import asynccontextmanager

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from mcp_server import transports
    from mcp_server.transports import AuthMiddleware

    seen = {}

    async def endpoint(request):
        context = require_execution_context()
        seen["entrypoint"] = context.entrypoint
        seen["projects"] = sorted(context.scopes.projects)
        return JSONResponse({"ok": True})

    user = _FakeUser("agent")

    @asynccontextmanager
    async def fake_db_session():
        yield object()

    async def fake_authenticate_request(db, token):
        return user, {"projects": ["p1", "p2"], "entities": []}

    monkeypatch.setattr(transports, "get_mcp_settings", lambda: _mcp_settings())
    monkeypatch.setattr(transports, "get_db_session", fake_db_session)
    monkeypatch.setattr(transports, "authenticate_request", fake_authenticate_request)

    app = Starlette(routes=[Route("/mcp", endpoint, methods=["POST"])])
    app.add_middleware(AuthMiddleware)

    assert get_execution_context() is None
    response = TestClient(app).post(
        "/mcp", headers={"Authorization": "Bearer some-token"}
    )
    assert response.status_code == 200
    assert seen["entrypoint"] == "mcp"
    assert seen["projects"] == ["p1", "p2"]
    # The request's context must not leak into later work on this task.
    assert get_execution_context() is None


def _mcp_settings():
    class Settings:
        class mcp:
            class auth:
                pass

    Settings.mcp.auth.require_auth = True
    return Settings()
