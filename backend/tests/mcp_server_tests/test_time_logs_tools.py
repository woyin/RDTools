"""Tests for TimeLogs MCP tools."""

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

    import mcp_server.tools.time_logs as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


async def _create_work_item(db_session, seed_project, seed_user):
    from app.models.work_item import WorkItem

    item = WorkItem(
        title="测试工时工作项",
        project_id=seed_project.id,
        type="task",
        priority="medium",
        reporter_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    return item


@pytest.mark.asyncio
async def test_list_time_logs_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.time_logs import list_time_logs

    item = await _create_work_item(db_session, seed_project, seed_user)
    result = await list_time_logs(work_item_id=str(item.id))
    data = json.loads(result)
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_create_time_log(db_session, seed_user, seed_project):
    from mcp_server.tools.time_logs import create_time_log

    set_current_user(seed_user)
    item = await _create_work_item(db_session, seed_project, seed_user)

    result = await create_time_log(
        work_item_id=str(item.id),
        hours=3.5,
        logged_date="2025-01-15",
        description="开发工作",
        activity_type="development",
    )
    assert "已创建" in result
