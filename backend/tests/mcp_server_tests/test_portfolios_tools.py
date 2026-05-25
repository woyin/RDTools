"""Tests for Portfolios MCP tools."""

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

    import mcp_server.tools.portfolios as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_portfolios_empty(db_session):
    """list_portfolios 在空库时应返回空列表。"""
    from mcp_server.tools.portfolios import list_portfolios

    result = await list_portfolios()
    data = json.loads(result)
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_create_portfolio(db_session):
    """create_portfolio 应返回包含 '已创建' 的确认信息。"""
    from mcp_server.tools.portfolios import create_portfolio

    result = await create_portfolio(
        name="测试投资组合",
        key="PF01",
        description="测试投资组合描述",
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_portfolio(db_session):
    """get_portfolio 应能返回已创建的投资组合。"""
    from mcp_server.tools.portfolios import create_portfolio, get_portfolio

    created = await create_portfolio(
        name="待查询投资组合",
        key="PF02",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    portfolio_id = data["id"]

    result = await get_portfolio(portfolio_id)
    assert "待查询投资组合" in result


@pytest.mark.asyncio
async def test_update_portfolio(db_session):
    """update_portfolio 应返回包含 '已更新' 的确认信息。"""
    from mcp_server.tools.portfolios import create_portfolio, update_portfolio

    created = await create_portfolio(
        name="待更新投资组合",
        key="PF03",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    portfolio_id = data["id"]

    result = await update_portfolio(
        portfolio_id=portfolio_id,
        name="更新后投资组合",
    )
    assert "已更新" in result


@pytest.mark.asyncio
async def test_delete_portfolio(db_session):
    """delete_portfolio 应返回包含 '已删除' 的确认信息。"""
    from mcp_server.tools.portfolios import create_portfolio, delete_portfolio

    created = await create_portfolio(
        name="待删除投资组合",
        key="PF04",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    portfolio_id = data["id"]

    result = await delete_portfolio(portfolio_id=portfolio_id)
    assert "已删除" in result
