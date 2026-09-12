"""迭代（Sprint）MCP 工具。

提供迭代的增删改查以及启动和关闭能力。
"""

import json
import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_confirmation,
    format_error,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.sprint import Sprint, SprintStatus
from app.sprints.schemas import SprintCreate, SprintResponse, SprintUpdate


@mcp.tool()
async def list_sprints(
    project_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出迭代。可按项目和状态筛选。

    Args:
        project_id: 项目 UUID（可选）
        status: 迭代状态（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
        "status": status,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Sprint, SprintResponse, filters, page, page_size
        )


@mcp.tool()
async def get_sprint(sprint_id: str) -> str:
    """根据 ID 获取单个迭代的详细信息。

    Args:
        sprint_id: 迭代 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Sprint, uuid.UUID(sprint_id), readonly=True)
        if error:
            return error
        resp = SprintResponse.model_validate(item).model_dump()
        return format_item("Sprint", resp)


@mcp.tool()
async def create_sprint(
    name: str,
    project_id: str,
    goal: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    """创建一个新的迭代。

    Args:
        name: 迭代名称（必填）
        project_id: 所属项目 UUID（必填）
        goal: 迭代目标（可选）
        start_date: 开始日期，格式 YYYY-MM-DD（可选）
        end_date: 结束日期，格式 YYYY-MM-DD（可选）
    """
    data: dict[str, Any] = {
        "name": name,
        "project_id": uuid.UUID(project_id),
    }
    if goal is not None:
        data["goal"] = goal
    if start_date is not None:
        from datetime import date as _date
        data["start_date"] = _date.fromisoformat(start_date)
    if end_date is not None:
        from datetime import date as _date
        data["end_date"] = _date.fromisoformat(end_date)

    async with get_db_session() as db:
        return await create_and_respond(
            db, Sprint, SprintResponse, data, identifier_field="name"
        )


@mcp.tool()
async def update_sprint(
    sprint_id: str,
    name: str | None = None,
    goal: str | None = None,
    status: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    """更新迭代的字段。

    Args:
        sprint_id: 迭代 UUID（必填）
        name: 新名称（可选）
        goal: 新目标（可选）
        status: 新状态（可选）
        start_date: 新开始日期（可选）
        end_date: 新结束日期（可选）
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if goal is not None:
        data["goal"] = goal
    if status is not None:
        data["status"] = status
    if start_date is not None:
        from datetime import date as _date
        data["start_date"] = _date.fromisoformat(start_date)
    if end_date is not None:
        from datetime import date as _date
        data["end_date"] = _date.fromisoformat(end_date)

    async with get_db_session() as db:
        return await update_and_respond(
            db, Sprint, SprintResponse, uuid.UUID(sprint_id), data
        )


@mcp.tool()
async def delete_sprint(sprint_id: str) -> str:
    """删除指定迭代。

    Args:
        sprint_id: 迭代 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Sprint, uuid.UUID(sprint_id))


@mcp.tool()
async def start_sprint(sprint_id: str) -> str:
    """启动迭代，将状态设为 active。

    Args:
        sprint_id: 迭代 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Sprint, uuid.UUID(sprint_id))
        if error:
            return error
        if item.status not in (SprintStatus.planning.value, SprintStatus.planning):
            return format_error("只有处于 planning 状态的迭代才能启动")
        item.status = SprintStatus.active.value
        await db.flush()
        await db.refresh(item)
        resp = SprintResponse.model_validate(item).model_dump()
        return (
            format_confirmation("Sprint", str(item.id), "启动")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


@mcp.tool()
async def close_sprint(sprint_id: str) -> str:
    """关闭迭代，将状态设为 completed。

    Args:
        sprint_id: 迭代 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Sprint, uuid.UUID(sprint_id))
        if error:
            return error
        if item.status not in (SprintStatus.active.value, SprintStatus.active):
            return format_error("只有处于 active 状态的迭代才能关闭")
        item.status = SprintStatus.completed.value
        await db.flush()
        await db.refresh(item)
        resp = SprintResponse.model_validate(item).model_dump()
        return (
            format_confirmation("Sprint", str(item.id), "关闭")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


# --- A17: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.sprint import Sprint as _Sprint

_register_policy("list_sprints", _ToolPolicy(
    resource="sprints", action="view", collection=True))
_register_policy("get_sprint", _ToolPolicy(
    resource="sprints", action="view", project_source="object",
    model=_Sprint, object_id_argument="sprint_id"))
_register_policy("create_sprint", _ToolPolicy(
    resource="sprints", action="create", project_source="argument"))
_register_policy("update_sprint", _ToolPolicy(
    resource="sprints", action="edit", project_source="object",
    model=_Sprint, object_id_argument="sprint_id"))
_register_policy("delete_sprint", _ToolPolicy(
    resource="sprints", action="delete", project_source="object",
    model=_Sprint, object_id_argument="sprint_id"))
_register_policy("start_sprint", _ToolPolicy(
    resource="sprints", action="edit", project_source="object",
    model=_Sprint, object_id_argument="sprint_id"))
_register_policy("close_sprint", _ToolPolicy(
    resource="sprints", action="edit", project_source="object",
    model=_Sprint, object_id_argument="sprint_id"))
