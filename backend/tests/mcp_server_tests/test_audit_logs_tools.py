"""Tests for AuditLogs MCP tools."""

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

    import mcp_server.tools.audit_logs as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_audit_logs_empty(db_session, seed_user):
    from app.models.user import UserRole
    from mcp_server.session import set_current_user
    from mcp_server.tools.audit_logs import list_audit_logs

    seed_user.role = UserRole.admin.value
    await db_session.flush()
    set_current_user(seed_user)
    result = await list_audit_logs()
    data = json.loads(result)
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_list_audit_logs_with_filters(db_session, seed_user):
    from app.models.user import UserRole
    from mcp_server.session import set_current_user
    from mcp_server.tools.audit_logs import list_audit_logs
    from app.models.audit_log import AuditLog

    log = AuditLog(
        action="create",
        entity_type="work_item",
        user_id=seed_user.id,
    )
    db_session.add(log)
    seed_user.role = UserRole.admin.value
    await db_session.flush()
    set_current_user(seed_user)

    result = await list_audit_logs(action="create", entity_type="work_item")
    data = json.loads(result)
    assert data["total"] == 1
