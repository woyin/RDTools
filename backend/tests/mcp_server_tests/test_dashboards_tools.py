"""Tests for Dashboards MCP tools."""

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

    import mcp_server.tools.dashboards as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_dashboards_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.dashboards import list_dashboards

    result = await list_dashboards(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_dashboard(db_session, seed_user, seed_project):
    from mcp_server.tools.dashboards import create_dashboard

    set_current_user(seed_user)
    result = await create_dashboard(
        name="项目仪表盘",
        project_id=str(seed_project.id),
        is_shared=True,
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_dashboard(db_session, seed_user, seed_project):
    from mcp_server.tools.dashboards import create_dashboard, get_dashboard

    set_current_user(seed_user)
    created = await create_dashboard(
        name="查询测试仪表盘",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    dashboard_id = data["id"]

    result = await get_dashboard(dashboard_id)
    assert "查询测试仪表盘" in result


@pytest.mark.asyncio
async def test_update_dashboard(db_session, seed_user, seed_project):
    from mcp_server.tools.dashboards import create_dashboard, update_dashboard

    set_current_user(seed_user)
    created = await create_dashboard(
        name="待更新仪表盘",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    dashboard_id = data["id"]

    result = await update_dashboard(
        dashboard_id=dashboard_id,
        name="更新后仪表盘",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_get_dashboard_not_found(db_session, seed_user, seed_project):
    """get_dashboard 对不存在的 ID 应返回错误。"""
    from mcp_server.tools.dashboards import get_dashboard
    import uuid as _uuid

    result = await get_dashboard(str(_uuid.uuid4()))
    assert "错误" in result
    assert "未找到" in result


@pytest.mark.asyncio
async def test_create_dashboard_with_layout(db_session, seed_user, seed_project):
    """create_dashboard 带 layout 参数应成功。"""
    from mcp_server.tools.dashboards import create_dashboard

    set_current_user(seed_user)
    result = await create_dashboard(
        name="带布局仪表盘",
        project_id=str(seed_project.id),
        layout='{"columns": 3}',
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_update_dashboard_optional_fields(db_session, seed_user, seed_project):
    """update_dashboard 应能更新 is_shared 和 layout。"""
    from mcp_server.tools.dashboards import create_dashboard, update_dashboard

    set_current_user(seed_user)
    created = await create_dashboard(
        name="待更新布局仪表盘",
        project_id=str(seed_project.id),
    )
    dashboard_id = json.loads(created.strip().split("\n")[1])["id"]

    result = await update_dashboard(
        dashboard_id=dashboard_id,
        is_shared=True,
        layout='{"columns": 2}',
    )
    assert "已更新" in result
