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


@pytest.mark.asyncio
async def test_get_work_item_not_found(db_session, seed_user, seed_project):
    """get_work_item 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.work_items import get_work_item
    import uuid as _uuid

    result = await get_work_item(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_create_work_item_with_optional_fields(db_session, seed_user, seed_project):
    """create_work_item 带 description/owner_id/parent_id 应成功。"""
    from mcp_server.tools.work_items import create_work_item, get_work_item

    set_current_user(seed_user)
    # 先创建父工作项
    parent = await create_work_item(
        title="父工作项",
        project_id=str(seed_project.id),
    )
    parent_data = json.loads(parent.strip().split("\n")[1])
    parent_id = parent_data["id"]

    result = await create_work_item(
        title="带选项的工作项",
        project_id=str(seed_project.id),
        item_type="task",
        priority="high",
        description="这是一个详细描述",
        owner_id=str(seed_user.id),
        parent_id=parent_id,
    )
    assert "已创建" in result
    data = json.loads(result.strip().split("\n")[1])
    assert data["description"] == "这是一个详细描述"


@pytest.mark.asyncio
async def test_update_work_item_optional_fields(db_session, seed_user, seed_project):
    """update_work_item 应能更新 description/status/priority/owner_id。"""
    from mcp_server.tools.work_items import create_work_item, update_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待更新全部字段",
        project_id=str(seed_project.id),
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_work_item(
        item_id=item_id,
        description="新描述",
        status="ready_for_planning",
        priority="critical",
        owner_id=str(seed_user.id),
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_transition_work_item_not_found(db_session, seed_user, seed_project):
    """transition_work_item 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.work_items import transition_work_item
    import uuid as _uuid

    result = await transition_work_item(
        item_id=str(_uuid.uuid4()),
        new_status="ready_for_planning",
    )
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_assign_work_item(db_session, seed_user, seed_project):
    """assign_work_item 应能成功分配负责人。"""
    from mcp_server.tools.work_items import create_work_item, assign_work_item

    set_current_user(seed_user)
    created = await create_work_item(
        title="待分配工作项",
        project_id=str(seed_project.id),
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await assign_work_item(
        item_id=item_id,
        owner_id=str(seed_user.id),
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_bulk_update_work_items(db_session, seed_user, seed_project):
    """bulk_update_work_items 应能批量更新多个工作项。"""
    from mcp_server.tools.work_items import create_work_item, bulk_update_work_items

    set_current_user(seed_user)
    created1 = await create_work_item(
        title="批量更新项1",
        project_id=str(seed_project.id),
    )
    id1 = json.loads(created1.strip().split("\n")[1])["id"]

    created2 = await create_work_item(
        title="批量更新项2",
        project_id=str(seed_project.id),
    )
    id2 = json.loads(created2.strip().split("\n")[1])["id"]

    result = await bulk_update_work_items(
        item_ids=[id1, id2],
        status="ready_for_planning",
        priority="high",
        owner_id=str(seed_user.id),
    )
    data = json.loads(result)
    assert len(data["updated"]) == 2
    assert len(data["errors"]) == 0


@pytest.mark.asyncio
async def test_bulk_update_work_items_partial_error(db_session, seed_user, seed_project):
    """bulk_update_work_items 对部分不存在的 ID 应返回错误列表。"""
    from mcp_server.tools.work_items import create_work_item, bulk_update_work_items
    import uuid as _uuid

    set_current_user(seed_user)
    created = await create_work_item(
        title="批量更新有效项",
        project_id=str(seed_project.id),
    )
    valid_id = json.loads(created.strip().split("\n")[1])["id"]
    fake_id = str(_uuid.uuid4())

    result = await bulk_update_work_items(
        item_ids=[valid_id, fake_id],
        status="in_progress",
    )
    data = json.loads(result)
    assert len(data["updated"]) == 1
    assert len(data["errors"]) == 1
    assert fake_id in data["errors"]


@pytest.mark.asyncio
async def test_bulk_update_work_items_no_fields(db_session, seed_user, seed_project):
    """bulk_update_work_items 不提供更新字段时应返回错误。"""
    from mcp_server.tools.work_items import create_work_item, bulk_update_work_items

    set_current_user(seed_user)
    created = await create_work_item(
        title="批量更新无字段",
        project_id=str(seed_project.id),
    )
    item_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await bulk_update_work_items(item_ids=[item_id])
    assert "错误" in result
