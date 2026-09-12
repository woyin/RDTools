"""Tests for Filters MCP tools."""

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

    import mcp_server.tools.filters as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_saved_filters_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.filters import list_saved_filters
    from mcp_server.session import set_current_user

    set_current_user(seed_user)
    result = await list_saved_filters(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_saved_filter(db_session, seed_user, seed_project):
    from mcp_server.tools.filters import create_saved_filter

    set_current_user(seed_user)
    result = await create_saved_filter(
        name="高优先级筛选",
        project_id=str(seed_project.id),
        conditions=[{"field": "priority", "operator": "eq", "value": "high"}],
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_saved_filter(db_session, seed_user, seed_project):
    from mcp_server.tools.filters import create_saved_filter, get_saved_filter

    set_current_user(seed_user)
    created = await create_saved_filter(
        name="查询测试筛选",
        project_id=str(seed_project.id),
        conditions=[],
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    filter_id = data["id"]

    result = await get_saved_filter(filter_id)
    assert "查询测试筛选" in result


@pytest.mark.asyncio
async def test_delete_saved_filter(db_session, seed_user, seed_project):
    from mcp_server.tools.filters import create_saved_filter, delete_saved_filter

    set_current_user(seed_user)
    created = await create_saved_filter(
        name="待删除筛选",
        project_id=str(seed_project.id),
        conditions=[],
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    filter_id = data["id"]

    result = await delete_saved_filter(filter_id=filter_id)
    assert "已删除" in result
