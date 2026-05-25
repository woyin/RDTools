"""Tests for MCP API key management helpers."""

import json
import uuid

import pytest

from mcp_server.auth import authenticate_request, hash_api_key


@pytest.mark.asyncio
async def test_create_key_returns_raw_key_and_persisted_api_key(db_session, seed_user):
    from manage_api_keys import create_key

    raw_key, api_key = await create_key(
        db_session,
        name="CI key",
        user_id=seed_user.id,
        scopes=["tools:read", "tools:write"],
    )

    assert raw_key.startswith("rdtools_sk_")
    assert api_key.name == "CI key"
    assert api_key.user_id == seed_user.id
    assert api_key.key_hash == hash_api_key(raw_key)
    assert raw_key.startswith(api_key.key_prefix)
    assert json.loads(api_key.scope_entities) == ["tools:read", "tools:write"]

    user, scopes = await authenticate_request(db_session, raw_key)
    assert user.id == seed_user.id
    assert scopes["entities"] == ["tools:read", "tools:write"]


@pytest.mark.asyncio
async def test_list_keys_returns_api_keys(db_session, seed_user):
    from manage_api_keys import create_key, list_keys

    await create_key(db_session, "First key", seed_user.id, ["tools:read"])
    await create_key(db_session, "Second key", seed_user.id, ["tools:write"])

    keys = await list_keys(db_session)

    assert [key.name for key in keys] == ["First key", "Second key"]


@pytest.mark.asyncio
async def test_revoke_key_deactivates_existing_key(db_session, seed_user):
    from manage_api_keys import create_key, revoke_key

    _, api_key = await create_key(db_session, "Old key", seed_user.id, [])

    revoked = await revoke_key(db_session, api_key.id)
    await db_session.refresh(api_key)

    assert revoked is True
    assert api_key.is_active is False


@pytest.mark.asyncio
async def test_revoke_key_returns_false_for_missing_key(db_session):
    from manage_api_keys import revoke_key

    revoked = await revoke_key(db_session, uuid.uuid4())

    assert revoked is False
