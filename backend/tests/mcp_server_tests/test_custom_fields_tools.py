"""Tests for CustomFields MCP tools."""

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

    import mcp_server.tools.custom_fields as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_custom_fields_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.custom_fields import list_custom_fields

    result = await list_custom_fields(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_custom_field(db_session, seed_user, seed_project):
    from mcp_server.tools.custom_fields import create_custom_field

    result = await create_custom_field(
        project_id=str(seed_project.id),
        name="优先级",
        field_key="priority_field",
        field_type="select",
        options={"choices": ["高", "中", "低"]},
        required=True,
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_custom_field(db_session, seed_user, seed_project):
    from mcp_server.tools.custom_fields import create_custom_field, get_custom_field

    created = await create_custom_field(
        project_id=str(seed_project.id),
        name="评分",
        field_key="score_field",
        field_type="number",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    field_id = data["id"]

    result = await get_custom_field(field_id)
    assert "评分" in result


@pytest.mark.asyncio
async def test_update_custom_field(db_session, seed_user, seed_project):
    from mcp_server.tools.custom_fields import create_custom_field, update_custom_field

    created = await create_custom_field(
        project_id=str(seed_project.id),
        name="标签",
        field_key="tag_field",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    field_id = data["id"]

    result = await update_custom_field(field_id=field_id, name="新标签")
    assert "已更新" in result


@pytest.mark.asyncio
async def test_get_custom_field_not_found(db_session, seed_user, seed_project):
    """get_custom_field 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.custom_fields import get_custom_field
    import uuid as _uuid

    result = await get_custom_field(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_create_custom_field_with_optional_fields(db_session, seed_user, seed_project):
    """create_custom_field 带 default_value 和 description 应成功。"""
    from mcp_server.tools.custom_fields import create_custom_field

    result = await create_custom_field(
        project_id=str(seed_project.id),
        name="完整字段",
        field_key="full_field",
        field_type="text",
        options={"max_length": 100},
        required=True,
        default_value="默认值",
        description="字段描述",
        sort_order=5,
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_update_custom_field_optional_fields(db_session, seed_user, seed_project):
    """update_custom_field 应能更新 field_type/options/required/default_value/description/sort_order。"""
    from mcp_server.tools.custom_fields import create_custom_field, update_custom_field

    created = await create_custom_field(
        project_id=str(seed_project.id),
        name="待更新完整字段",
        field_key="updatable_field",
    )
    field_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_custom_field(
        field_id=field_id,
        field_type="select",
        options={"choices": ["A", "B"]},
        required=True,
        default_value="A",
        description="更新后描述",
        sort_order=10,
    )
    assert "已更新" in result
