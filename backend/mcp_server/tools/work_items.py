"""工作项（WorkItem）MCP 工具。

提供工作项的增删改查、状态流转、分配和批量更新能力。
"""

import json
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.permission import PermissionAction
from app.models.work_item import WorkItem, WorkItemPriority, WorkItemType, WorkItemStatus
from app.work_items.access import (
    WorkItemPrincipal,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items.commands import create_work_item as create_work_item_command
from app.work_items.commands import update_work_item as update_work_item_command
from app.work_items.schemas import WorkItemCreate, WorkItemResponse, WorkItemUpdate
from app.work_items.status import (
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
)
from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    format_confirmation,
    format_error,
    format_item,
    format_list,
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
    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    try:
        payload = WorkItemCreate(
            title=title,
            project_id=uuid.UUID(project_id),
            type=WorkItemType(item_type),
            priority=WorkItemPriority(priority),
            description=description,
            owner_id=uuid.UUID(owner_id) if owner_id else None,
            parent_id=uuid.UUID(parent_id) if parent_id else None,
        )
    except ValueError as exc:
        return format_error(f"无效的参数: {exc}")

    async with get_db_session() as db:
        try:
            item = await create_work_item_command(
                db,
                WorkItemPrincipal.from_request(user),
                payload,
                entrypoint="mcp",
            )
        except HTTPException as exc:
            return format_error(str(exc.detail))
        resp = WorkItemResponse.model_validate(item).model_dump()
        return (
            format_confirmation("WorkItem", str(item.id), "创建")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


@mcp.tool()
async def update_work_item(
    item_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    owner_id: str | None = None,
    expected_revision: int | None = None,
    sprint_id: str | None = None,
) -> str:
    """更新工作项的字段（与 Web 同口径：权限、工作流、版本约束）。

    Args:
        item_id: 工作项 UUID（必填）
        title: 新标题（可选）
        description: 新描述（可选）
        status: 新状态（可选）
        priority: 新优先级（可选）
        owner_id: 新负责人 UUID（可选）
        expected_revision: 读取时看到的版本号；提供后并发更新返回冲突而不是覆盖
        sprint_id: 新迭代 UUID（暂不支持；提供时返回错误）
    """
    if sprint_id is not None:
        return format_error("暂不支持按迭代更新工作项", "sprint_id", sprint_id)
    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    try:
        payload = WorkItemUpdate.model_validate({
            key: value
            for key, value in {
                "title": title,
                "description": description,
                "status": status,
                "priority": priority,
                "owner_id": owner_id,
                "expected_revision": expected_revision,
            }.items()
            if value is not None
        })
    except ValueError as exc:
        return format_error(f"无效的参数: {exc}")

    async with get_db_session() as db:
        try:
            item = await update_work_item_command(
                db,
                WorkItemPrincipal.from_request(user),
                uuid.UUID(item_id),
                payload,
                entrypoint="mcp",
            )
        except WorkItemStatusRejected as exc:
            return format_error(str(exc))
        except WorkItemStatusConflict:
            return format_error("事项已被其他人更新，请刷新后重试", "code", "revision_conflict")
        except WorkItemStatusNotFound:
            return format_error("事项不存在", "id", item_id)
        except HTTPException as exc:
            return format_error(str(exc.detail))
        resp = WorkItemResponse.model_validate(item).model_dump()
        return (
            format_confirmation("WorkItem", str(item.id), "更新")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


@mcp.tool()
async def delete_work_item(item_id: str) -> str:
    """删除指定工作项。

    Args:
        item_id: 工作项 UUID
    """
    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    async with get_db_session() as db:
        try:
            item = await get_visible_work_item(
                db,
                WorkItemPrincipal.from_request(user),
                uuid.UUID(item_id),
                PermissionAction.delete,
            )
        except HTTPException as exc:
            return format_error(str(exc.detail), "id", item_id)
        await db.delete(item)
        return format_confirmation("WorkItem", item_id, "删除")


@mcp.tool()
async def transition_work_item(item_id: str, new_status: str) -> str:
    """将工作项流转到新的状态。仅允许符合预定义状态机的合法流转。

    Args:
        item_id: 工作项 UUID
        new_status: 目标状态名称
    """
    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    async with get_db_session() as db:
        try:
            item = await update_work_item_command(
                db,
                WorkItemPrincipal.from_request(user),
                uuid.UUID(item_id),
                WorkItemUpdate(status=WorkItemStatus(new_status)),
                entrypoint="mcp",
            )
        except WorkItemStatusRejected as exc:
            return format_error(str(exc))
        except WorkItemStatusConflict:
            return format_error("事项已被其他人更新，请刷新后重试", "code", "revision_conflict")
        except WorkItemStatusNotFound:
            return format_error("事项不存在", "id", item_id)
        except HTTPException as exc:
            return format_error(str(exc.detail))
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
    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    try:
        owner_uuid = uuid.UUID(owner_id)
    except ValueError as exc:
        return format_error(f"无效的 UUID: {exc}")

    async with get_db_session() as db:
        try:
            item = await update_work_item_command(
                db,
                WorkItemPrincipal.from_request(user),
                uuid.UUID(item_id),
                WorkItemUpdate(owner_id=owner_uuid),
                entrypoint="mcp",
            )
        except WorkItemStatusRejected as exc:
            return format_error(str(exc))
        except WorkItemStatusConflict:
            return format_error("事项已被其他人更新，请刷新后重试", "code", "revision_conflict")
        except WorkItemStatusNotFound:
            return format_error("事项不存在", "id", item_id)
        except HTTPException as exc:
            return format_error(str(exc.detail))
        resp = WorkItemResponse.model_validate(item).model_dump()
        return (
            format_confirmation("WorkItem", str(item.id), "指派")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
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
