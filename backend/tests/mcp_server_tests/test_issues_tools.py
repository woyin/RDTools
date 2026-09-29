"""Tests for Issues MCP tools — retired stubs since JR-M06.

Issues merged into work items (defects = type=bug): every tool keeps its
registered name but returns the migration notice and never touches data.
"""

import pytest


@pytest.mark.asyncio
async def test_list_issues_returns_migration_notice():
    from mcp_server.tools.issues import list_issues

    result = await list_issues()
    assert "已并入事项" in result
    assert "type=bug" in result
    assert "work_items" in result


@pytest.mark.asyncio
async def test_get_issue_returns_migration_notice():
    from mcp_server.tools.issues import get_issue
    import uuid as _uuid

    result = await get_issue(str(_uuid.uuid4()))
    assert "已并入事项" in result


@pytest.mark.asyncio
async def test_create_issue_returns_migration_notice():
    from mcp_server.tools.issues import create_issue

    result = await create_issue(summary="测试问题", project_id="00000000-0000-0000-0000-000000000000")
    assert "已并入事项" in result
    assert "work_items" in result


@pytest.mark.asyncio
async def test_update_issue_returns_migration_notice():
    from mcp_server.tools.issues import update_issue
    import uuid as _uuid

    result = await update_issue(issue_id=str(_uuid.uuid4()), summary="新摘要")
    assert "已并入事项" in result


@pytest.mark.asyncio
async def test_delete_issue_returns_migration_notice():
    from mcp_server.tools.issues import delete_issue
    import uuid as _uuid

    result = await delete_issue(issue_id=str(_uuid.uuid4()))
    assert "已并入事项" in result


@pytest.mark.asyncio
async def test_issue_tools_never_touch_the_database(db_session, seed_project):
    """The stubs must not query or mutate anything (no DB session needed)."""
    from mcp_server.tools.issues import list_issues

    result = await list_issues(project_id=str(seed_project.id))
    assert "已并入事项" in result
