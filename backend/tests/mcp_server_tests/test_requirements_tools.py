"""Tests for Requirements MCP tools after JR-M08.

Requirement MCP tools keep their names for client compatibility but return a
static migration notice (requirements merged into work items) without
touching stored data.
"""

import pytest

from mcp_server.session import set_current_user

pytestmark = pytest.mark.asyncio


async def test_list_requirements_returns_migration_notice(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import list_requirements

    set_current_user(seed_user)
    result = await list_requirements(project_id=str(seed_project.id))
    assert "并入" in result


async def test_create_requirement_returns_migration_notice(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import create_requirement

    set_current_user(seed_user)
    result = await create_requirement(
        title="测试需求",
        project_id=str(seed_project.id),
        requirement_type="functional",
        priority="high",
    )
    assert "并入" in result
    assert "requirement_kind" in result


async def test_get_requirement_returns_migration_notice(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import get_requirement
    import uuid as _uuid

    set_current_user(seed_user)
    result = await get_requirement(str(_uuid.uuid4()))
    assert "并入" in result


async def test_update_requirement_returns_migration_notice(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import update_requirement
    import uuid as _uuid

    set_current_user(seed_user)
    result = await update_requirement(
        requirement_id=str(_uuid.uuid4()),
        title="更新后标题",
    )
    assert "并入" in result


async def test_delete_requirement_returns_migration_notice(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import delete_requirement
    import uuid as _uuid

    set_current_user(seed_user)
    result = await delete_requirement(str(_uuid.uuid4()))
    assert "并入" in result


async def test_create_requirement_with_optional_fields_returns_notice(db_session, seed_user, seed_project):
    from mcp_server.tools.requirements import create_requirement

    set_current_user(seed_user)
    result = await create_requirement(
        title="带选项的需求",
        project_id=str(seed_project.id),
        requirement_type="non_functional",
        priority="high",
        description="详细描述",
        acceptance_criteria="满足条件即通过",
    )
    assert "并入" in result
