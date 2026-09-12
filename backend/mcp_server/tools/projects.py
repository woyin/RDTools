"""项目（Project）MCP 工具。

提供项目的增删改查能力，支持按投资组合和状态筛选。
"""

import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.project import Project
from app.projects.schemas import ProjectCreate, ProjectResponse, ProjectUpdate


@mcp.tool()
async def list_projects(
    portfolio_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出项目。可按投资组合和状态筛选。

    Args:
        portfolio_id: 投资组合 UUID（可选）
        status: 项目状态（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "portfolio_id": uuid.UUID(portfolio_id) if portfolio_id else None,
        "status": status,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Project, ProjectResponse, filters, page, page_size
        )


@mcp.tool()
async def get_project(project_id: str) -> str:
    """根据 ID 获取单个项目的详细信息。

    Args:
        project_id: 项目 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Project, uuid.UUID(project_id), readonly=True)
        if error:
            return error
        resp = ProjectResponse.model_validate(item).model_dump()
        return format_item("Project", resp)


@mcp.tool()
async def create_project(
    name: str,
    key: str,
    description: str | None = None,
    portfolio_id: str | None = None,
) -> str:
    """创建一个新的项目。

    Args:
        name: 项目名称（必填）
        key: 项目唯一标识键（必填）
        description: 详细描述（可选）
        portfolio_id: 所属投资组合 UUID（可选）
    """
    data: dict[str, Any] = {
        "name": name,
        "key": key,
    }
    if description is not None:
        data["description"] = description
    if portfolio_id is not None:
        data["portfolio_id"] = uuid.UUID(portfolio_id)

    user = get_current_user()
    if user:
        data["owner_id"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, Project, ProjectResponse, data, identifier_field="key"
        )


@mcp.tool()
async def update_project(
    project_id: str,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """更新项目的字段。

    Args:
        project_id: 项目 UUID（必填）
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
            db, Project, ProjectResponse, uuid.UUID(project_id), data
        )


@mcp.tool()
async def delete_project(project_id: str) -> str:
    """删除指定项目。

    Args:
        project_id: 项目 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Project, uuid.UUID(project_id))


# --- A17: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

_register_policy("list_projects", _ToolPolicy(
    resource="projects", action="view", collection=True))
_register_policy("get_project", _ToolPolicy(
    resource="projects", action="view", project_source="argument"))
_register_policy("create_project", _ToolPolicy(
    resource="projects", action="create", project_source="none"))
_register_policy("update_project", _ToolPolicy(
    resource="projects", action="edit", project_source="argument"))
_register_policy("delete_project", _ToolPolicy(
    resource="projects", action="delete", project_source="argument"))
