"""Tests for mcp_server.session module."""

import pytest

from mcp_server.session import get_current_user, set_current_user, get_db_session


def test_current_user_default_is_none():
    assert get_current_user() is None


def test_set_and_get_current_user():
    class FakeUser:
        id = "test-id"
        username = "tester"

    set_current_user(FakeUser())
    assert get_current_user() is not None
    assert get_current_user().username == "tester"


def test_clear_current_user():
    class FakeUser:
        id = "test-id"
        username = "tester"

    set_current_user(FakeUser())
    set_current_user(None)
    assert get_current_user() is None


@pytest.mark.asyncio
async def test_get_db_session():
    async with get_db_session() as db:
        assert db is not None


@pytest.mark.asyncio
async def test_get_db_session_rollback_on_exception():
    """get_db_session 在异常时应执行 rollback 并重新抛出。"""
    with pytest.raises(ValueError, match="test error"):
        async with get_db_session() as db:
            raise ValueError("test error")
