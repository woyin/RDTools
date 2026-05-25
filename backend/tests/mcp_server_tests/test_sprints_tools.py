"""Tests for Sprints MCP tools."""

import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    """将所有 tool 内部的 get_db_session 替换为测试内存数据库 session。"""

    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.sprints as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_sprints_empty(db_session, seed_project):
    """list_sprints 在空库时应返回空列表。"""
    from mcp_server.tools.sprints import list_sprints

    result = await list_sprints(project_id=str(seed_project.id))
    data = json.loads(result)
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_create_sprint(db_session, seed_project):
    """create_sprint 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.sprints import create_sprint

    result = await create_sprint(
        name="Sprint 1",
        project_id=str(seed_project.id),
        goal="完成第一个迭代",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_sprint(db_session, seed_project):
    """get_sprint 应能返回已创建的迭代。"""
    from mcp_server.tools.sprints import create_sprint, get_sprint

    created = await create_sprint(
        name="待查询迭代",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    sprint_id = data["id"]

    result = await get_sprint(sprint_id)
    assert "待查询迭代" in result


@pytest.mark.asyncio
async def test_update_sprint(db_session, seed_project):
    """update_sprint 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.sprints import create_sprint, update_sprint

    created = await create_sprint(
        name="待更新迭代",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    sprint_id = data["id"]

    result = await update_sprint(
        sprint_id=sprint_id,
        name="更新后迭代",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_sprint(db_session, seed_project):
    """delete_sprint 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.sprints import create_sprint, delete_sprint

    created = await create_sprint(
        name="待删除迭代",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    sprint_id = data["id"]

    result = await delete_sprint(sprint_id=sprint_id)
    assert "已删除" in result


@pytest.mark.asyncio
async def test_start_sprint(db_session, seed_project):
    """start_sprint 应将状态设为 active。"""
    from mcp_server.tools.sprints import create_sprint, start_sprint

    created = await create_sprint(
        name="待启动迭代",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    sprint_id = data["id"]

    result = await start_sprint(sprint_id)
    assert "已启动" in result
    assert "active" in result


@pytest.mark.asyncio
async def test_close_sprint(db_session, seed_project):
    """close_sprint 应将状态设为 completed。"""
    from mcp_server.tools.sprints import create_sprint, start_sprint, close_sprint

    created = await create_sprint(
        name="待关闭迭代",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    sprint_id = data["id"]

    await start_sprint(sprint_id)
    result = await close_sprint(sprint_id)
    assert "已关闭" in result
    assert "completed" in result
