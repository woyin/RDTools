"""Tests for Requirements MCP tools."""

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

    import mcp_server.tools.requirements as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_requirements(db_session, seed_user, seed_project):
    """list_requirements 在空库时应返回空列表。"""
    from mcp_server.tools.requirements import list_requirements

    result = await list_requirements(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_requirement(db_session, seed_user, seed_project):
    """create_requirement 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.requirements import create_requirement

    set_current_user(seed_user)
    result = await create_requirement(
        title="测试需求",
        project_id=str(seed_project.id),
        requirement_type="functional",
        priority="high",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_requirement(db_session, seed_user, seed_project):
    """get_requirement 应能返回已创建的需求。"""
    from mcp_server.tools.requirements import create_requirement, get_requirement

    set_current_user(seed_user)
    created = await create_requirement(
        title="待查询需求",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    req_id = data["id"]

    result = await get_requirement(req_id)
    assert "待查询需求" in result


@pytest.mark.asyncio
async def test_update_requirement(db_session, seed_user, seed_project):
    """update_requirement 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.requirements import create_requirement, update_requirement

    set_current_user(seed_user)
    created = await create_requirement(
        title="待更新需求",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    req_id = data["id"]

    result = await update_requirement(
        requirement_id=req_id,
        title="更新后标题",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_requirement(db_session, seed_user, seed_project):
    """delete_requirement 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.requirements import create_requirement, delete_requirement

    set_current_user(seed_user)
    created = await create_requirement(
        title="待删除需求",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    req_id = data["id"]

    result = await delete_requirement(requirement_id=req_id)
    assert "已删除" in result
