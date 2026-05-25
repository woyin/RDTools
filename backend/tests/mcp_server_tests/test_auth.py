"""Tests for mcp_server.auth module."""

import hashlib
import json
import uuid

import pytest

from app.models.api_key import ApiKey
from app.models.user import User
from mcp_server.auth import authenticate_request, generate_api_key, hash_api_key


def test_hash_api_key():
    raw = "rdtools_sk_test1234567890abcdef"
    hashed = hash_api_key(raw)
    assert hashed == hashlib.sha256(raw.encode()).hexdigest()


def test_generate_api_key_format():
    raw, hashed, prefix = generate_api_key()
    assert raw.startswith("rdtools_sk_")
    assert len(raw) > 20
    assert prefix.startswith("rdtools_sk_")
    assert len(prefix) == len("rdtools_sk_") + 8
    assert hashed == hash_api_key(raw)


@pytest.mark.asyncio
async def test_authenticate_with_api_key(db_session, seed_user):
    raw, hashed, prefix = generate_api_key()
    key = ApiKey(
        name="Test Key",
        key_hash=hashed,
        key_prefix=prefix,
        user_id=seed_user.id,
        scope_projects="[]",
        scope_entities="[]",
    )
    db_session.add(key)
    await db_session.flush()
    user, scopes = await authenticate_request(db_session, raw)
    assert user is not None
    assert user.id == seed_user.id
    assert scopes["projects"] == []
    assert scopes["entities"] == []


@pytest.mark.asyncio
async def test_authenticate_with_invalid_key(db_session):
    user, scopes = await authenticate_request(db_session, "rdtools_sk_invalid")
    assert user is None


@pytest.mark.asyncio
async def test_authenticate_with_jwt_token(db_session, seed_user):
    from app.core.security import create_access_token

    token = create_access_token(data={"sub": str(seed_user.id)})
    user, scopes = await authenticate_request(db_session, token)
    assert user is not None
    assert user.id == seed_user.id
    assert scopes is None
