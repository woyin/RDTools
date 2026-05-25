"""Tests for Teams MCP tools."""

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

    import mcp_server.tools.teams as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_teams_empty(db_session):
    """list_teams 在空库时应返回空列表。"""
    from mcp_server.tools.teams import list_teams

    result = await list_teams()
    data = json.loads(result)
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_create_team(db_session):
    """create_team 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.teams import create_team

    result = await create_team(
        name="测试团队",
        key="TM01",
        description="测试团队描述",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_team(db_session):
    """get_team 应能返回已创建的团队。"""
    from mcp_server.tools.teams import create_team, get_team

    created = await create_team(
        name="待查询团队",
        key="TM02",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    team_id = data["id"]

    result = await get_team(team_id)
    assert "待查询团队" in result


@pytest.mark.asyncio
async def test_update_team(db_session):
    """update_team 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.teams import create_team, update_team

    created = await create_team(
        name="待更新团队",
        key="TM03",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    team_id = data["id"]

    result = await update_team(
        team_id=team_id,
        name="更新后团队",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_team(db_session):
    """delete_team 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.teams import create_team, delete_team

    created = await create_team(
        name="待删除团队",
        key="TM04",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    team_id = data["id"]

    result = await delete_team(team_id=team_id)
    assert "已删除" in result


@pytest.mark.asyncio
async def test_add_team_member(db_session, seed_user):
    """add_team_member 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.teams import create_team, add_team_member

    created = await create_team(
        name="成员测试团队",
        key="TM05",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    team_id = data["id"]

    result = await add_team_member(
        team_id=team_id,
        user_id=str(seed_user.id),
        role="member",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_remove_team_member(db_session, seed_user):
    """remove_team_member 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.teams import create_team, add_team_member, remove_team_member

    created = await create_team(
        name="移除成员团队",
        key="TM06",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    team_id = data["id"]

    await add_team_member(
        team_id=team_id,
        user_id=str(seed_user.id),
        role="member",
    )

    result = await remove_team_member(
        team_id=team_id,
        user_id=str(seed_user.id),
    )
    assert "已删除" in result
