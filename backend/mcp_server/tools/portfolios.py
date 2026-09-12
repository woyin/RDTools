"""投资组合（Portfolio）MCP 工具。

提供投资组合的增删改查能力，支持按状态筛选。
"""

import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.portfolio import Portfolio
from app.portfolios.schemas import PortfolioCreate, PortfolioResponse, PortfolioUpdate


@mcp.tool()
async def list_portfolios(
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出投资组合。可按状态筛选。

    Args:
        status: 投资组合状态（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "status": status,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Portfolio, PortfolioResponse, filters, page, page_size
        )


@mcp.tool()
async def get_portfolio(portfolio_id: str) -> str:
    """根据 ID 获取单个投资组合的详细信息。

    Args:
        portfolio_id: 投资组合 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Portfolio, uuid.UUID(portfolio_id), readonly=True)
        if error:
            return error
        resp = PortfolioResponse.model_validate(item).model_dump()
        return format_item("Portfolio", resp)


@mcp.tool()
async def create_portfolio(
    name: str,
    key: str,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """创建一个新的投资组合。

    Args:
        name: 投资组合名称（必填）
        key: 投资组合唯一标识键（必填）
        description: 详细描述（可选）
        status: 状态（可选，默认 active）
    """
    data: dict[str, Any] = {
        "name": name,
        "key": key,
    }
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status

    async with get_db_session() as db:
        return await create_and_respond(
            db, Portfolio, PortfolioResponse, data, identifier_field="key"
        )


@mcp.tool()
async def update_portfolio(
    portfolio_id: str,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """更新投资组合的字段。

    Args:
        portfolio_id: 投资组合 UUID（必填）
        name: 新名称（可选）
        description: 新描述（可选）
        status: 新状态（可选）
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status

    async with get_db_session() as db:
        return await update_and_respond(
            db, Portfolio, PortfolioResponse, uuid.UUID(portfolio_id), data
        )


@mcp.tool()
async def delete_portfolio(portfolio_id: str) -> str:
    """删除指定投资组合。

    Args:
        portfolio_id: 投资组合 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Portfolio, uuid.UUID(portfolio_id))


# --- A31: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.portfolio import Portfolio as _Portfolio

_register_policy("list_portfolios", _ToolPolicy(
    resource="projects", action="view", collection=True))
_register_policy("get_portfolio", _ToolPolicy(
    resource="projects", action="view", project_source="object",
    model=_Portfolio, object_id_argument="portfolio_id"))
_register_policy("create_portfolio", _ToolPolicy(
    resource="projects", action="create", project_source="none"))
_register_policy("update_portfolio", _ToolPolicy(
    resource="projects", action="edit", project_source="object",
    model=_Portfolio, object_id_argument="portfolio_id"))
_register_policy("delete_portfolio", _ToolPolicy(
    resource="projects", action="delete", project_source="object",
    model=_Portfolio, object_id_argument="portfolio_id"))
