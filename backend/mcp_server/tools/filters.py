"""保存的筛选器（SavedFilter）MCP 工具。

提供筛选器的查询、创建和删除能力。
"""

import json
import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from sqlalchemy import func, select

from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_error,
    format_item,
    format_list,
    get_entity_or_error,
    parse_filters,
)

from app.models.saved_filter import SavedFilter
from app.filters.schemas import SavedFilterResponse


@mcp.tool()
async def list_saved_filters(
    project_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出保存的筛选器。可按项目筛选。

    Args:
        project_id: 项目 UUID（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    caller = get_current_user()
    if caller is None:
        return format_error("未认证：缺少调用身份")

    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
    })
    async with get_db_session() as db:
        stmt = select(SavedFilter).where(SavedFilter.owner_id == caller.id)
        for key, value in filters.items():
            if value is not None:
                stmt = stmt.where(getattr(SavedFilter, key) == value)
        total = (
            await db.execute(
                select(func.count())
                .select_from(SavedFilter)
                .where(SavedFilter.owner_id == caller.id)
            )
        ).scalar() or 0
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        rows = (await db.execute(stmt)).scalars().all()
        data = [SavedFilterResponse.model_validate(row).model_dump() for row in rows]
        return format_list(data, page=page, total=total)


@mcp.tool()
async def get_saved_filter(filter_id: str) -> str:
    """根据 ID 获取单个筛选器的详细信息。

    Args:
        filter_id: 筛选器 UUID
    """
    caller = get_current_user()
    if caller is None:
        return format_error("未认证：缺少调用身份")

    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, SavedFilter, uuid.UUID(filter_id), readonly=True)
        if error:
            return error
        if item.owner_id != caller.id:
            return format_error("只能访问自己的筛选器")
        resp = SavedFilterResponse.model_validate(item).model_dump()
        return format_item("SavedFilter", resp)


@mcp.tool()
async def create_saved_filter(
    name: str,
    project_id: str | None = None,
    is_shared: bool = False,
    conditions: list[dict] | None = None,
    sort: dict | None = None,
) -> str:
    """创建一个新的保存筛选器。

    Args:
        name: 筛选器名称（必填）
        project_id: 所属项目 UUID（可选）
        is_shared: 是否共享，默认 False
        conditions: 筛选条件列表（可选）
        sort: 排序配置（可选）
    """
    data: dict[str, Any] = {
        "name": name,
        "is_shared": is_shared,
        "conditions": json.dumps(conditions or [], ensure_ascii=False),
    }
    if project_id is not None:
        data["project_id"] = uuid.UUID(project_id)
    if sort is not None:
        data["sort"] = json.dumps(sort, ensure_ascii=False)

    user = get_current_user()
    if user:
        data["owner_id"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, SavedFilter, SavedFilterResponse, data, identifier_field="name"
        )


@mcp.tool()
async def delete_saved_filter(filter_id: str) -> str:
    """删除指定的保存筛选器。

    Args:
        filter_id: 筛选器 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, SavedFilter, uuid.UUID(filter_id))


# --- A30: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

# Saved filters are personal; the tools scope reads to the caller itself.
_register_policy("list_saved_filters", _ToolPolicy(
    resource="interactions", action="view", collection=True))
_register_policy("get_saved_filter", _ToolPolicy(
    resource="interactions", action="view"))
_register_policy("create_saved_filter", _ToolPolicy(
    resource="interactions", action="create", project_source="argument"))
_register_policy("delete_saved_filter", _ToolPolicy(
    resource="interactions", action="delete"))
