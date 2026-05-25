"""Tests for Test Runs MCP tools."""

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

    import mcp_server.tools.test_runs as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_test_runs_empty(db_session, seed_project):
    """list_test_runs 在空库时应返回空列表。"""
    from mcp_server.tools.test_runs import list_test_runs

    result = await list_test_runs(project_id=str(seed_project.id))
    data = json.loads(result)
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_create_test_run(db_session, seed_project):
    """create_test_run 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.test_runs import create_test_run

    result = await create_test_run(
        name="回归测试执行",
        project_id=str(seed_project.id),
        description="v1.0 回归测试",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_test_run(db_session, seed_project):
    """get_test_run 应能返回已创建的测试执行。"""
    from mcp_server.tools.test_runs import create_test_run, get_test_run

    created = await create_test_run(
        name="待查询测试执行",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    tr_id = data["id"]

    result = await get_test_run(tr_id)
    assert "待查询测试执行" in result


@pytest.mark.asyncio
async def test_update_test_run(db_session, seed_project):
    """update_test_run 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.test_runs import create_test_run, update_test_run

    created = await create_test_run(
        name="待更新测试执行",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    tr_id = data["id"]

    result = await update_test_run(
        test_run_id=tr_id,
        name="更新后测试执行",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_test_run(db_session, seed_project):
    """delete_test_run 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.test_runs import create_test_run, delete_test_run

    created = await create_test_run(
        name="待删除测试执行",
        project_id=str(seed_project.id),
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    tr_id = data["id"]

    result = await delete_test_run(test_run_id=tr_id)
    assert "已删除" in result
