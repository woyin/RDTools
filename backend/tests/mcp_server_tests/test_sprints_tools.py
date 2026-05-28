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


@pytest.mark.asyncio
async def test_get_sprint_not_found(db_session, seed_project):
    """get_sprint 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.sprints import get_sprint
    import uuid as _uuid

    result = await get_sprint(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_create_sprint_with_optional_fields(db_session, seed_project):
    """create_sprint 带 start_date/end_date 应成功。"""
    from mcp_server.tools.sprints import create_sprint

    result = await create_sprint(
        name="Sprint 完整",
        project_id=str(seed_project.id),
        goal="完整目标",
        start_date="2026-06-01",
        end_date="2026-06-14",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_update_sprint_optional_fields(db_session, seed_project):
    """update_sprint 应能更新 goal/status/start_date/end_date。"""
    from mcp_server.tools.sprints import create_sprint, update_sprint

    created = await create_sprint(
        name="待更新全部字段",
        project_id=str(seed_project.id),
    )
    sprint_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_sprint(
        sprint_id=sprint_id,
        goal="新目标",
        status="active",
        start_date="2026-07-01",
        end_date="2026-07-14",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_start_sprint_not_found(db_session, seed_project):
    """start_sprint 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.sprints import start_sprint
    import uuid as _uuid

    result = await start_sprint(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_start_sprint_not_planning(db_session, seed_project):
    """start_sprint 对非 planning 状态的迭代应返回错误。"""
    from mcp_server.tools.sprints import create_sprint, start_sprint

    created = await create_sprint(
        name="非planning迭代",
        project_id=str(seed_project.id),
    )
    sprint_id = json.loads(created.strip().split("\n")[1])["id"]

    # 先启动使状态变为 active
    await start_sprint(sprint_id)

    # 再次启动应失败
    result = await start_sprint(sprint_id)
    assert "错误" in result


@pytest.mark.asyncio
async def test_close_sprint_not_found(db_session, seed_project):
    """close_sprint 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.sprints import close_sprint
    import uuid as _uuid

    result = await close_sprint(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_close_sprint_not_active(db_session, seed_project):
    """close_sprint 对非 active 状态的迭代应返回错误。"""
    from mcp_server.tools.sprints import create_sprint, close_sprint

    created = await create_sprint(
        name="planning状态关闭",
        project_id=str(seed_project.id),
    )
    sprint_id = json.loads(created.strip().split("\n")[1])["id"]

    # planning 状态直接关闭应失败
    result = await close_sprint(sprint_id)
    assert "错误" in result
