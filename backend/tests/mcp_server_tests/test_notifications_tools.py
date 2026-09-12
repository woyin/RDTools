"""Tests for Notifications MCP tools."""

import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from mcp_server.session import set_current_user


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.notifications as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_notifications_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.notifications import list_notifications
    from mcp_server.session import set_current_user

    set_current_user(seed_user)
    result = await list_notifications(user_id=str(seed_user.id))
    data = json.loads(result)
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_update_notification_preferences(db_session, seed_user, seed_project):
    from mcp_server.tools.notifications import update_notification_preferences
    from app.models.notification_preference import NotificationPreference

    pref = NotificationPreference(
        user_id=seed_user.id,
        event_type="work_item.created",
        channels='["in_app"]',
        enabled=True,
    )
    db_session.add(pref)
    await db_session.flush()
    await db_session.refresh(pref)

    result = await update_notification_preferences(
        preference_id=str(pref.id),
        enabled=False,
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_update_notification_preferences_no_data(db_session, seed_user):
    from mcp_server.tools.notifications import update_notification_preferences

    result = await update_notification_preferences(
        preference_id=str(seed_user.id),
    )
    assert "错误" in result
