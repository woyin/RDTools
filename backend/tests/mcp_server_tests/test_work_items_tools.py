"""Tests for Work Items MCP tools."""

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

    import mcp_server.tools.work_items as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_work_items(db_session, seed_user, seed_project):
    """list_work_items 在空库时应返回空列表。"""
    from mcp_server.tools.work_items import list_work_items

    result = await list_work_items(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_work_item(db_session, seed_user, seed_project):
    """create_work_item 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.work_items import create_work_item

    set_current_user(seed_user)
    result = await create_work_item(
        title="测试工作项",
        project_id=str(seed_project.id),
        item_type="task",
        priority="high",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_work_item(db_session, seed_user, seed_project):
    """get_work_item 应能返回已创建的工作项。"""
    from mcp_server.tools.work_items import create_work_item, get_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待查询工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    result = await get_work_item(item_id)
    assert "待查询工作项" in result


@pytest.mark.asyncio
async def test_update_work_item(db_session, seed_user, seed_project):
    """update_work_item 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.work_items import create_work_item, update_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待更新工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    result = await update_work_item(
        item_id=item_id,
        title="更新后标题",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_work_item(db_session, seed_user, seed_project):
    """delete_work_item 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.work_items import create_work_item, delete_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待删除工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    result = await delete_work_item(item_id=item_id)
    assert "已删除" in result


@pytest.mark.asyncio
async def test_transition_work_item(db_session, seed_user, seed_project):
    """transition_work_item 在合法流转时应成功。"""
    from mcp_server.tools.work_items import (
        create_work_item,
        transition_work_item,
    )

    set_current_user(seed_user)
    created = await create_work_item(
        title="待流转工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    # needs_triage -> ready_for_planning (合法)
    result = await transition_work_item(
        item_id=item_id,
        new_status="ready_for_planning",
    )
    assert "已流转" in result


@pytest.mark.asyncio
async def test_transition_work_item_invalid(db_session, seed_user, seed_project):
    """transition_work_item 在非法流转时应返回错误。"""
    from mcp_server.tools.work_items import (
        create_work_item,
        transition_work_item,
    )

    set_current_user(seed_user)
    created = await create_work_item(
        title="非法流转工作项",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    item_id = data["id"]

    # needs_triage -> done (非法)
    result = await transition_work_item(
        item_id=item_id,
        new_status="done",
    )
    assert "错误" in result
