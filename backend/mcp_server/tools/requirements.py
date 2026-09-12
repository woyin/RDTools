"""需求（Requirement）MCP 工具。

提供需求的增删改查能力，支持按项目、状态、优先级和类型筛选。
"""

import json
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

from app.models.requirement import Requirement
from app.requirements.schemas import (
    RequirementCreate,
    RequirementResponse,
    RequirementUpdate,
)


@mcp.tool()
async def list_requirements(
    project_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    requirement_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出需求。可按项目、状态、优先级和需求类型筛选。

    Args:
        project_id: 项目 UUID（可选）
        status: 需求状态（可选）
        priority: 优先级（可选）
        requirement_type: 需求类型（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
        "status": status,
        "priority": priority,
        "type": requirement_type,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Requirement, RequirementResponse, filters, page, page_size
        )


@mcp.tool()
async def get_requirement(requirement_id: str) -> str:
    """根据 ID 获取单个需求的详细信息。

    Args:
        requirement_id: 需求 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(
            db, Requirement, uuid.UUID(requirement_id)
        )
        if error:
            return error
        resp = RequirementResponse.model_validate(item).model_dump()
        return format_item("Requirement", resp)


@mcp.tool()
async def create_requirement(
    title: str,
    project_id: str,
    requirement_type: str = "functional",
    priority: str = "medium",
    description: str | None = None,
    acceptance_criteria: str | None = None,
) -> str:
    """创建一个新的需求。

    Args:
        title: 需求标题（必填）
        project_id: 所属项目 UUID（必填）
        requirement_type: 需求类型，默认 functional
        priority: 优先级，默认 medium
        description: 详细描述（可选）
        acceptance_criteria: 验收标准（可选）
    """
    data: dict[str, Any] = {
        "title": title,
        "project_id": uuid.UUID(project_id),
        "type": requirement_type,
        "priority": priority,
    }
    if description is not None:
        data["description"] = description
    if acceptance_criteria is not None:
        data["acceptance_criteria"] = acceptance_criteria

    user = get_current_user()
    if user:
        data["reporter_id"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, Requirement, RequirementResponse, data, identifier_field="title"
        )


@mcp.tool()
async def update_requirement(
    requirement_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
) -> str:
    """更新需求的字段。

    Args:
        requirement_id: 需求 UUID（必填）
        title: 新标题（可选）
        description: 新描述（可选）
        status: 新状态（可选）
        priority: 新优先级（可选）
    """
    data: dict[str, Any] = {}
    if title is not None:
        data["title"] = title
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status
    if priority is not None:
        data["priority"] = priority

    async with get_db_session() as db:
        return await update_and_respond(
            db,
            Requirement,
            RequirementResponse,
            uuid.UUID(requirement_id),
            data,
        )


@mcp.tool()
async def delete_requirement(requirement_id: str) -> str:
    """删除指定需求。

    Args:
        requirement_id: 需求 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(
            db, Requirement, uuid.UUID(requirement_id)
        )

# --- A17: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.requirement import Requirement as _Requirement

_register_policy("list_requirements", _ToolPolicy(
    resource="requirements", action="view", collection=True))
_register_policy("get_requirement", _ToolPolicy(
    resource="requirements", action="view", project_source="object",
    model=_Requirement, object_id_argument="requirement_id"))
_register_policy("create_requirement", _ToolPolicy(
    resource="requirements", action="create", project_source="argument"))
_register_policy("update_requirement", _ToolPolicy(
    resource="requirements", action="edit", project_source="object",
    model=_Requirement, object_id_argument="requirement_id"))
_register_policy("delete_requirement", _ToolPolicy(
    resource="requirements", action="delete", project_source="object",
    model=_Requirement, object_id_argument="requirement_id"))
