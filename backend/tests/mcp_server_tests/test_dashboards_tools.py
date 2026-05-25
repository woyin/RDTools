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
