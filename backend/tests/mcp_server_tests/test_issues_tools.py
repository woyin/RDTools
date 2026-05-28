"""Tests for Issues MCP tools."""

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

    import mcp_server.tools.issues as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_issues(db_session, seed_user, seed_project):
    """list_issues 在空库时应返回空列表。"""
    from mcp_server.tools.issues import list_issues

    result = await list_issues(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_issue(db_session, seed_user, seed_project):
    """create_issue 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.issues import create_issue

    set_current_user(seed_user)
    result = await create_issue(
        summary="测试问题",
        project_id=str(seed_project.id),
        issue_type="bug",
        priority="high",
        severity="major",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_issue(db_session, seed_user, seed_project):
    """get_issue 应能返回已创建的问题。"""
    from mcp_server.tools.issues import create_issue, get_issue

    set_current_user(seed_user)
    created = await create_issue(
        summary="待查询问题",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    issue_id = data["id"]

    result = await get_issue(issue_id)
    assert "待查询问题" in result


@pytest.mark.asyncio
async def test_update_issue(db_session, seed_user, seed_project):
    """update_issue 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.issues import create_issue, update_issue

    set_current_user(seed_user)
    created = await create_issue(
        summary="待更新问题",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    issue_id = data["id"]

    result = await update_issue(
        issue_id=issue_id,
        summary="更新后摘要",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_issue(db_session, seed_user, seed_project):
    """delete_issue 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.issues import create_issue, delete_issue

    set_current_user(seed_user)
    created = await create_issue(
        summary="待删除问题",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    issue_id = data["id"]

    result = await delete_issue(issue_id=issue_id)
    assert "已删除" in result


@pytest.mark.asyncio
async def test_get_issue_not_found(db_session, seed_user, seed_project):
    """get_issue 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.issues import get_issue
    import uuid as _uuid

    result = await get_issue(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_create_issue_with_optional_fields(db_session, seed_user, seed_project):
    """create_issue 带 description 和 assignee_id 应成功。"""
    from mcp_server.tools.issues import create_issue

    set_current_user(seed_user)
    result = await create_issue(
        summary="带选项的问题",
        project_id=str(seed_project.id),
        issue_type="bug",
        priority="high",
        severity="blocker",
        description="详细描述内容",
        assignee_id=str(seed_user.id),
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_update_issue_optional_fields(db_session, seed_user, seed_project):
    """update_issue 应能更新 description/status/priority/severity。"""
    from mcp_server.tools.issues import create_issue, update_issue

    set_current_user(seed_user)
    created = await create_issue(
        summary="待更新全部字段",
        project_id=str(seed_project.id),
    )
    issue_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_issue(
        issue_id=issue_id,
        description="新描述",
        status="in_progress",
        priority="critical",
        severity="blocker",
    )
    assert "已更新" in result
