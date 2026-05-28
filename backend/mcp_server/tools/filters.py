"""保存的筛选器（SavedFilter）MCP 工具。

提供筛选器的查询、创建和删除能力。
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
)

from app.models.saved_filter import SavedFilter
from app.filters.schemas import SavedFilterCreate, SavedFilterResponse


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
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, SavedFilter, SavedFilterResponse, filters, page, page_size
        )


@mcp.tool()
async def get_saved_filter(filter_id: str) -> str:
    """根据 ID 获取单个筛选器的详细信息。

    Args:
        filter_id: 筛选器 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, SavedFilter, uuid.UUID(filter_id), readonly=True)
        if error:
            return error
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
