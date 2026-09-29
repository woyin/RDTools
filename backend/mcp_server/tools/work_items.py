"""工作项（WorkItem）MCP 工具。

提供工作项的增删改查、状态流转、分配和批量更新能力。
"""

import json
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.permission import PermissionAction
from app.models.user import User
from app.models.work_item import (
    WorkItem,
    WorkItemPriority,
    WorkItemStatus,
    WorkItemType,
)
from app.work_items.access import (
    WorkItemPrincipal,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items.commands import create_work_item as create_work_item_command
from app.work_items.commands import update_work_item as update_work_item_command
from app.work_items.schemas import WorkItemCreate, WorkItemResponse, WorkItemUpdate
from app.work_items.status import (
    BatchStatusTransitionRejected,
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
    change_work_items_status,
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
    item_type: str = "story",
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
        item_type: 类型，默认 story（需求请用 story/epic + requirement_kind）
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


async def _bulk_set_fields(
    db: AsyncSession,
    user: User,
    item_ids: list[str],
    updates: dict[str, Any],
) -> str:
    """Legacy pure-field bulk update: per-item governed updates.

    Keeps the historical partial-success protocol — one failing item becomes
    an error row, the others still apply.
    """
    principal = WorkItemPrincipal.from_request(user)
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for raw_id in item_ids:
        try:
            item = await update_work_item_command(
                db,
                principal,
                uuid.UUID(raw_id),
                WorkItemUpdate.model_validate(updates),
                entrypoint="mcp",
            )
        except WorkItemStatusRejected as exc:
            errors.append({"id": raw_id, "code": "invalid_transition", "error": str(exc)})
            continue
        except WorkItemStatusConflict:
            errors.append({
                "id": raw_id,
                "code": "revision_conflict",
                "error": "事项已被其他人更新，请刷新后重试",
            })
            continue
        except WorkItemStatusNotFound:
            errors.append({"id": raw_id, "code": "not_found", "error": "事项不存在"})
            continue
        except HTTPException as exc:
            errors.append({"id": raw_id, "error": str(exc.detail)})
            continue
        results.append(WorkItemResponse.model_validate(item).model_dump())
    return json.dumps(
        {"updated": results, "errors": errors},
        ensure_ascii=False,
        default=str,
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

    涉及 status 的批量流转是原子的（全有或全无）；仅含 priority/owner 的
    请求保留逐项部分成功语义。混合状态与其它字段的组合不被支持。

    Args:
        item_ids: 工作项 UUID 列表
        status: 统一设置的状态（可选；与其它字段混用会被拒绝）
        priority: 统一设置的优先级（可选）
        owner_id: 统一设置的负责人 UUID（可选）
        sprint_id: 统一设置的迭代 UUID（暂不支持；提供时返回错误）
    """
    if sprint_id is not None:
        return format_error("暂不支持按迭代批量更新工作项", "sprint_id", sprint_id)

    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    if status is None and priority is None and owner_id is None:
        return format_error("至少需要提供一个要更新的字段")

    if status is not None and (priority is not None or owner_id is not None):
        # Reject unsupported combinations BEFORE any write: the status part
        # is atomic and must not mix with partial-success field updates.
        return format_error("不支持将状态与其它字段批量混用；请分开调用")

    try:
        owner_uuid = uuid.UUID(owner_id) if owner_id else None
    except ValueError as exc:
        return format_error(f"无效的 UUID: {exc}")

    async with get_db_session() as db:
        if status is not None:
            try:
                updated = await change_work_items_status(
                    db,
                    user,
                    [uuid.UUID(raw_id) for raw_id in item_ids],
                    status,
                    entrypoint="mcp",
                )
            except BatchStatusTransitionRejected as exc:
                failures = [
                    {
                        "id": str(failure.work_item_id),
                        "code": failure.code,
                        "error": failure.reason,
                    }
                    for failure in exc.failures
                ]
                return json.dumps(
                    {"updated": [], "errors": failures},
                    ensure_ascii=False,
                    default=str,
                )
            except HTTPException as exc:
                # Permission failures must not leak target IDs.
                return format_error(str(exc.detail))
            return json.dumps(
                {
                    "updated": [
                        WorkItemResponse.model_validate(item).model_dump()
                        for item in updated
                    ],
                    "errors": [],
                },
                ensure_ascii=False,
                default=str,
            )

        updates: dict[str, Any] = {}
        if priority is not None:
            updates["priority"] = priority
        if owner_uuid is not None:
            updates["owner_id"] = owner_uuid
        return await _bulk_set_fields(db, user, item_ids, updates)


@mcp.tool()
async def bulk_transition_work_items(
    item_ids: list[str],
    new_status: str,
    expected_revisions: dict[str, int] | None = None,
) -> str:
    """把多个工作项原子地流转到同一目标状态（全有或全无）。

    任一目标无权限、不存在、版本冲突或流转非法时，没有任何状态被修改。

    Args:
        item_ids: 工作项 UUID 列表
        new_status: 目标状态
        expected_revisions: 可选 {item_id: 期望版本}，提供后逐项 CAS
    """
    user = get_current_user()
    if user is None:
        return format_error("未认证：缺少调用身份")

    try:
        parsed_ids = [uuid.UUID(raw_id) for raw_id in item_ids]
    except ValueError as exc:
        return format_error(f"无效的 UUID: {exc}")

    parsed_revisions = (
        {uuid.UUID(key): value for key, value in expected_revisions.items()}
        if expected_revisions
        else None
    )

    async with get_db_session() as db:
        try:
            updated = await change_work_items_status(
                db,
                user,
                parsed_ids,
                new_status,
                expected_revisions=parsed_revisions,
                entrypoint="mcp",
            )
        except BatchStatusTransitionRejected as exc:
            failures = [
                {
                    "id": str(failure.work_item_id),
                    "code": failure.code,
                    "error": failure.reason,
                }
                for failure in exc.failures
            ]
            return json.dumps(
                {"updated": [], "errors": failures},
                ensure_ascii=False,
                default=str,
            )
        except HTTPException as exc:
            # Permission failures must not leak target IDs.
            return format_error(str(exc.detail))
        return json.dumps(
            {
                "updated": [
                    WorkItemResponse.model_validate(item).model_dump()
                    for item in updated
                ],
                "errors": [],
            },
            ensure_ascii=False,
            default=str,
        )

# --- A17: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

_register_policy("list_work_items", _ToolPolicy(
    resource="work_items", action="view", collection=True))
_register_policy("get_work_item", _ToolPolicy(
    resource="work_items", action="view", project_source="object",
    model=WorkItem, object_id_argument="item_id"))
_register_policy("create_work_item", _ToolPolicy(
    resource="work_items", action="create", project_source="argument"))
_register_policy("update_work_item", _ToolPolicy(
    resource="work_items", action="edit", project_source="object",
    model=WorkItem, object_id_argument="item_id"))
_register_policy("delete_work_item", _ToolPolicy(
    resource="work_items", action="delete", project_source="object",
    model=WorkItem, object_id_argument="item_id"))
_register_policy("transition_work_item", _ToolPolicy(
    resource="work_items", action="edit", project_source="object",
    model=WorkItem, object_id_argument="item_id"))
_register_policy("assign_work_item", _ToolPolicy(
    resource="work_items", action="edit", project_source="object",
    model=WorkItem, object_id_argument="item_id"))
# Bulk tools enforce per-item authorization inside the governed use cases;
# the declaration documents the resource/action and no scope shortcut.
_register_policy("bulk_update_work_items", _ToolPolicy(
    resource="work_items", action="edit"))
_register_policy("bulk_transition_work_items", _ToolPolicy(
    resource="work_items", action="edit"))
