"""工作项（WorkItem）MCP 工具。

提供工作项的增删改查、状态流转、分配和批量更新能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import select

from app.models.work_item import WorkItem
from app.work_items.schemas import WorkItemCreate, WorkItemResponse, WorkItemUpdate
from app.work_items.service import ensure_status_transition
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
from mcp_server.session import get_current_user
from sqlalchemy.orm import noload


@mcp.tool()
async def list_work_items(
    project_id: str | None = None,
    sprint_id: str | None = None,
    status: str | None = None,
    owner_id: str | None = None,
    item_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出工作项。可按项目、迭代、状态、负责人和类型筛选。

    Args:
        project_id: 项目 UUID（可选）
        sprint_id: 迭代 UUID（可选，暂未使用）
        status: 工作项状态（可选）
        owner_id: 负责人 UUID（可选）
        item_type: 工作项类型（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
        "status": status,
        "owner_id": uuid.UUID(owner_id) if owner_id else None,
        "type": item_type,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, WorkItem, WorkItemResponse, filters, page, page_size
        )


@mcp.tool()
async def get_work_item(item_id: str) -> str:
    """根据 ID 获取单个工作项的详细信息。

    Args:
        item_id: 工作项 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, WorkItem, uuid.UUID(item_id), readonly=True)
        if error:
            return error
        resp = WorkItemResponse.model_validate(item).model_dump()
        return format_item("WorkItem", resp)


@mcp.tool()
async def create_work_item(
    title: str,
    project_id: str,
    item_type: str = "requirement",
    priority: str = "medium",
    description: str | None = None,
    owner_id: str | None = None,
    parent_id: str | None = None,
    sprint_id: str | None = None,
) -> str:
    """创建一个新的工作项。

    Args:
        title: 工作项标题（必填）
        project_id: 所属项目 UUID（必填）
        item_type: 类型，默认 requirement
        priority: 优先级，默认 medium
        description: 详细描述（可选）
        owner_id: 负责人 UUID（可选）
        parent_id: 父工作项 UUID（可选）
        sprint_id: 迭代 UUID（可选，暂未使用）
    """
    data: dict[str, Any] = {
        "title": title,
        "project_id": uuid.UUID(project_id),
        "type": item_type,
        "priority": priority,
    }
    if description is not None:
        data["description"] = description
    if owner_id:
        data["owner_id"] = uuid.UUID(owner_id)
    if parent_id:
        data["parent_id"] = uuid.UUID(parent_id)

    user = get_current_user()
    if user:
        data["reporter_id"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, WorkItem, WorkItemResponse, data, identifier_field="title"
        )


@mcp.tool()
async def update_work_item(
    item_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    owner_id: str | None = None,
    sprint_id: str | None = None,
) -> str:
    """更新工作项的字段。

    Args:
        item_id: 工作项 UUID（必填）
        title: 新标题（可选）
        description: 新描述（可选）
        status: 新状态（可选）
        priority: 新优先级（可选）
        owner_id: 新负责人 UUID（可选）
        sprint_id: 新迭代 UUID（可选，暂未使用）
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
    if owner_id is not None:
        data["owner_id"] = uuid.UUID(owner_id)

    async with get_db_session() as db:
        return await update_and_respond(
            db, WorkItem, WorkItemResponse, uuid.UUID(item_id), data
        )


@mcp.tool()
async def delete_work_item(item_id: str) -> str:
    """删除指定工作项。

    Args:
        item_id: 工作项 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, WorkItem, uuid.UUID(item_id))


@mcp.tool()
async def transition_work_item(item_id: str, new_status: str) -> str:
    """将工作项流转到新的状态。仅允许符合预定义状态机的合法流转。

    Args:
        item_id: 工作项 UUID
        new_status: 目标状态名称
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, WorkItem, uuid.UUID(item_id))
        if error:
            return error
        try:
            ensure_status_transition(item.status, new_status)
        except ValueError as exc:
            return format_error(str(exc))
        item.status = new_status
        await db.flush()
        await db.refresh(item)
        resp = WorkItemResponse.model_validate(item).model_dump()
        return (
            format_confirmation("WorkItem", str(item.id), "流转")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


@mcp.tool()
async def assign_work_item(item_id: str, owner_id: str) -> str:
    """将工作项分配给指定用户。

    Args:
        item_id: 工作项 UUID
        owner_id: 新负责人 UUID
    """
    async with get_db_session() as db:
        return await update_and_respond(
            db,
            WorkItem,
            WorkItemResponse,
            uuid.UUID(item_id),
            {"owner_id": uuid.UUID(owner_id)},
        )


@mcp.tool()
async def bulk_update_work_items(
    item_ids: list[str],
    status: str | None = None,
    priority: str | None = None,
    owner_id: str | None = None,
    sprint_id: str | None = None,
) -> str:
    """批量更新多个工作项的公共字段。

    Args:
        item_ids: 工作项 UUID 列表
        status: 统一设置的状态（可选）
        priority: 统一设置的优先级（可选）
        owner_id: 统一设置的负责人 UUID（可选）
        sprint_id: 统一设置的迭代 UUID（可选，暂未使用）
    """
    updates: dict[str, Any] = {}
    if status is not None:
        updates["status"] = status
    if priority is not None:
        updates["priority"] = priority
    if owner_id is not None:
        updates["owner_id"] = uuid.UUID(owner_id)

    if not updates:
        return format_error("至少需要提供一个要更新的字段")

    results: list[dict[str, Any]] = []
    errors: list[str] = []

    async with get_db_session() as db:
        ids = [uuid.UUID(raw_id) for raw_id in item_ids]
        stmt = select(WorkItem).options(noload("*")).where(WorkItem.id.in_(ids))
        result = await db.execute(stmt)
        items = {item.id: item for item in result.scalars().all()}

        for uid in ids:
            item = items.get(uid)
            if item is None:
                errors.append(str(uid))
                continue
            for key, value in updates.items():
                setattr(item, key, value)
            resp = WorkItemResponse.model_validate(item).model_dump()
            results.append(resp)

        if results:
            await db.flush()

    return json.dumps(
        {"updated": results, "errors": errors},
        ensure_ascii=False,
        default=str,
    )
