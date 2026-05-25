"""Tests for Webhooks MCP tools."""

import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.webhooks as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


def _create_webhook(seed_project, db_session):
    """Helper to create a webhook for testing."""
    from app.models.outbound_webhook import OutboundWebhook

    webhook = OutboundWebhook(
        project_id=seed_project.id,
        name="测试Webhook",
        url="https://example.com/webhook",
        secret="test_secret",
        enabled=True,
    )
    db_session.add(webhook)
    import asyncio
    asyncio.get_event_loop().run_until_complete(db_session.flush())
    asyncio.get_event_loop().run_until_complete(db_session.refresh(webhook))
    return webhook


@pytest.mark.asyncio
async def test_list_webhooks_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.webhooks import list_webhooks

    result = await list_webhooks(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_trigger_webhook(db_session, seed_user, seed_project):
    from mcp_server.tools.webhooks import trigger_webhook
    from app.models.outbound_webhook import OutboundWebhook

    webhook = OutboundWebhook(
        project_id=seed_project.id,
        name="触发测试Webhook",
        url="https://example.com/hook",
        enabled=True,
    )
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    result = await trigger_webhook(
        webhook_id=str(webhook.id),
        payload={"event": "test"},
    )
    assert "已记录" in result
