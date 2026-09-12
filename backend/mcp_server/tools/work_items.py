"""工作项（WorkItem）MCP 工具。

提供工作项的增删改查、状态流转、分配和批量更新能力。
"""

import json
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.work_item import WorkItem
from app.work_items.access import (
    WorkItemPrincipal,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items.schemas import WorkItemResponse
from app.work_items.service import ensure_status_transition
from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_confirmation,
    format_error,
    format_item,
    format_list,
    get_entity_or_error,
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
    """列出调用者可见的工作项。可按项目、状态、负责人和类型筛选。

    结果与 total 都只包含调用者可见的项目（成员/负责人，叠加 API Key
    scope 限制），过滤在分页之前生效。

    Args:
        project_id: 项目 UUID（可选）
        sprint_id: 迭代 UUID（暂不支持；提供时返回错误而不是被忽略）
        status: 工作项状态（可选）
        owner_id: 负责人 UUID（可选）
        item_type: 工作项类型（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    if sprint_id:
        return format_error("暂不支持按迭代筛选工作项", "sprint_id", sprint_id)

    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    try:
        parsed_filters: dict[str, Any] = {
            "project_id": uuid.UUID(project_id) if project_id else None,
            "owner_id": uuid.UUID(owner_id) if owner_id else None,
        }
    except ValueError as exc:
        return format_error(f"无效的 UUID: {exc}")

    principal = WorkItemPrincipal.from_request(user)
    page_size = max(1, min(page_size, 200))
    async with get_db_session() as db:
        base_query = visible_work_items_query(
            principal,
            project_id=parsed_filters["project_id"],
            status_filter=status,
            type_filter=item_type,
            owner_id=parsed_filters["owner_id"],
            limit=None,
        )
        total = (
            await db.execute(select(func.count()).select_from(base_query.subquery()))
        ).scalar() or 0
        page_query = base_query.offset((page - 1) * page_size).limit(page_size)
        rows = (await db.execute(page_query)).scalars().all()
        data = [WorkItemResponse.model_validate(item).model_dump() for item in rows]
        return format_list(data, page=page, total=total)


@mcp.tool()
async def get_work_item(item_id: str) -> str:
    """根据 ID 获取单个工作项的详细信息。与列表可见性同口径：非可见项目
    的事项返回错误，不泄露存在性。

    Args:
        item_id: 工作项 UUID
    """
    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    async with get_db_session() as db:
        try:
            item = await get_visible_work_item(
                db, WorkItemPrincipal.from_request(user), uuid.UUID(item_id)
            )
        except HTTPException as exc:
            return format_error(str(exc.detail), "id", item_id)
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
