"""Tests for Projects MCP tools."""

import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from mcp_server.session import set_current_user


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    """将所有 tool 内部的 get_db_session 替换为测试内存数据库 session。"""

    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.projects as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_projects_returns_items(db_session, seed_user, seed_project):
    """list_projects 应返回包含项目的列表。"""
    from mcp_server.tools.projects import list_projects

    result = await list_projects()
    data = json.loads(result)
    assert isinstance(data["items"], list)
    assert len(data["items"]) >= 1


@pytest.mark.asyncio
async def test_create_project(db_session, seed_user):
    """create_project 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.projects import create_project

    set_current_user(seed_user)
    result = await create_project(
        name="测试项目",
        key="TP01",
        description="测试项目描述",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_project(db_session, seed_user, seed_project):
    """get_project 应能返回已有项目。"""
    from mcp_server.tools.projects import get_project

    result = await get_project(str(seed_project.id))
    assert "Test Project" in result


@pytest.mark.asyncio
async def test_update_project(db_session, seed_user, seed_project):
    """update_project 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.projects import update_project

    result = await update_project(
        project_id=str(seed_project.id),
        name="更新后项目",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_project(db_session, seed_user, seed_project):
    """delete_project 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.projects import delete_project

    result = await delete_project(project_id=str(seed_project.id))
    assert "已删除" in result
