"""仪表盘（Dashboard）MCP 工具。

提供仪表盘的查询、创建和更新能力。
"""

import json
import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    create_and_respond,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.dashboard import Dashboard
from app.dashboards.schemas import DashboardCreate, DashboardResponse, DashboardUpdate


@mcp.tool()
async def list_dashboards(
    project_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出仪表盘。可按项目筛选。

    Args:
        project_id: 项目 UUID（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Dashboard, DashboardResponse, filters, page, page_size
        )


@mcp.tool()
async def get_dashboard(dashboard_id: str) -> str:
    """根据 ID 获取单个仪表盘的详细信息。

    Args:
        dashboard_id: 仪表盘 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Dashboard, uuid.UUID(dashboard_id), readonly=True)
        if error:
            return error
        resp = DashboardResponse.model_validate(item).model_dump()
        return format_item("Dashboard", resp)


@mcp.tool()
async def create_dashboard(
    name: str,
    project_id: str | None = None,
    is_shared: bool = False,
    layout: str | None = None,
) -> str:
    """创建一个新的仪表盘。

    Args:
        name: 仪表盘名称（必填）
        project_id: 所属项目 UUID（可选）
        is_shared: 是否共享，默认 False
        layout: 布局配置（可选）
    """
    data: dict[str, Any] = {
        "name": name,
        "is_shared": is_shared,
    }
    if project_id is not None:
        data["project_id"] = uuid.UUID(project_id)
    if layout is not None:
        data["layout"] = layout

    user = get_current_user()
    if user:
        data["owner_id"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, Dashboard, DashboardResponse, data, identifier_field="name"
        )


@mcp.tool()
async def update_dashboard(
    dashboard_id: str,
    name: str | None = None,
    is_shared: bool | None = None,
    layout: str | None = None,
) -> str:
    """更新仪表盘的属性。

    Args:
        dashboard_id: 仪表盘 UUID（必填）
        name: 新名称（可选）
        is_shared: 是否共享（可选）
        layout: 新布局配置（可选）
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if is_shared is not None:
        data["is_shared"] = is_shared
    if layout is not None:
        data["layout"] = layout

    async with get_db_session() as db:
        return await update_and_respond(
            db, Dashboard, DashboardResponse, uuid.UUID(dashboard_id), data
        )


# --- A29: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.dashboard import Dashboard as _Dashboard

_register_policy("list_dashboards", _ToolPolicy(
    resource="dashboards", action="view", collection=True))
_register_policy("get_dashboard", _ToolPolicy(
    resource="dashboards", action="view", project_source="object",
    model=_Dashboard, object_id_argument="dashboard_id"))
_register_policy("create_dashboard", _ToolPolicy(
    resource="dashboards", action="create", project_source="argument"))
_register_policy("update_dashboard", _ToolPolicy(
    resource="dashboards", action="edit", project_source="object",
    model=_Dashboard, object_id_argument="dashboard_id"))
