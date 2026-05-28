"""Tests for Test Cases MCP tools."""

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

    import mcp_server.tools.test_cases as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_test_cases_empty(db_session, seed_project):
    """list_test_cases 在空库时应返回空列表。"""
    from mcp_server.tools.test_cases import list_test_cases

    result = await list_test_cases(project_id=str(seed_project.id))
    data = json.loads(result)
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_create_test_case(db_session, seed_project):
    """create_test_case 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.test_cases import create_test_case

    result = await create_test_case(
        title="登录功能测试",
        project_id=str(seed_project.id),
        description="测试用户登录功能",
        priority="high",
        type="functional",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_test_case(db_session, seed_project):
    """get_test_case 应能返回已创建的测试用例。"""
    from mcp_server.tools.test_cases import create_test_case, get_test_case

    created = await create_test_case(
        title="注册功能测试",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    tc_id = data["id"]

    result = await get_test_case(tc_id)
    assert "注册功能测试" in result


@pytest.mark.asyncio
async def test_update_test_case(db_session, seed_project):
    """update_test_case 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.test_cases import create_test_case, update_test_case

    created = await create_test_case(
        title="待更新测试用例",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    tc_id = data["id"]

    result = await update_test_case(
        test_case_id=tc_id,
        title="更新后测试用例",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_test_case(db_session, seed_project):
    """delete_test_case 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.test_cases import create_test_case, delete_test_case

    created = await create_test_case(
        title="待删除测试用例",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    tc_id = data["id"]

    result = await delete_test_case(test_case_id=tc_id)
    assert "已删除" in result


@pytest.mark.asyncio
async def test_get_test_case_not_found(db_session, seed_project):
    """get_test_case 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.test_cases import get_test_case
    import uuid as _uuid

    result = await get_test_case(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_create_test_case_with_optional_fields(db_session, seed_project):
    """create_test_case 带 preconditions/steps/expected_result 应成功。"""
    from mcp_server.tools.test_cases import create_test_case

    result = await create_test_case(
        title="完整测试用例",
        project_id=str(seed_project.id),
        description="完整描述",
        priority="high",
        type="functional",
        preconditions="用户已登录",
        steps="1. 点击按钮\n2. 查看结果",
        expected_result="操作成功",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_update_test_case_optional_fields(db_session, seed_project):
    """update_test_case 应能更新 description/status/priority/type。"""
    from mcp_server.tools.test_cases import create_test_case, update_test_case

    created = await create_test_case(
        title="待更新全部字段",
        project_id=str(seed_project.id),
    )
    tc_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_test_case(
        test_case_id=tc_id,
        description="新描述",
        status="passed",
        priority="critical",
        type="functional",
    )
    assert "已更新" in result
