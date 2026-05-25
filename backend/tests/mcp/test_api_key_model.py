"""Tests for ApiKey model."""

import uuid

import pytest
from sqlalchemy import select

from app.models.api_key import ApiKey


@pytest.mark.asyncio
async def test_api_key_model_fields(db_session):
    key = ApiKey(
        name="Test Key",
        key_hash="abc123",
        key_prefix="rdtools_sk_a1b2c3d4",
        user_id=uuid.uuid4(),
        scope_projects="[]",
        scope_entities="[]",
    )
    db_session.add(key)
    await db_session.flush()
    await db_session.refresh(key)

    assert key.id is not None
    assert key.name == "Test Key"
    assert key.key_hash == "abc123"
    assert key.key_prefix == "rdtools_sk_a1b2c3d4"
    assert key.is_active is True
    assert key.expires_at is None
    assert key.created_at is not None


@pytest.mark.asyncio
async def test_api_key_default_scopes(db_session):
    key = ApiKey(
        name="Scoped Key",
        key_hash="def456",
        key_prefix="rdtools_sk_e5f6g7h8",
        user_id=uuid.uuid4(),
    )
    db_session.add(key)
    await db_session.flush()

    assert key.scope_projects == "[]"
    assert key.scope_entities == "[]"
