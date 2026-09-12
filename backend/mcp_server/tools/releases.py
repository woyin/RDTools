"""发布（Release）MCP 工具。

提供发布的增删改查以及启动和生成发布说明能力。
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

from app.models.release import Release, ReleaseStatus
from app.releases.schemas import ReleaseCreate, ReleaseResponse, ReleaseUpdate


@mcp.tool()
async def list_releases(
    project_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出发布。可按项目和状态筛选。

    Args:
        project_id: 项目 UUID（可选）
        status: 发布状态（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
        "status": status,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Release, ReleaseResponse, filters, page, page_size
        )


@mcp.tool()
async def get_release(release_id: str) -> str:
    """根据 ID 获取单个发布的详细信息。

    Args:
        release_id: 发布 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Release, uuid.UUID(release_id), readonly=True)
        if error:
            return error
        resp = ReleaseResponse.model_validate(item).model_dump()
        return format_item("Release", resp)


@mcp.tool()
async def create_release(
    name: str,
    version: str,
    project_id: str,
    description: str | None = None,
    target_date: str | None = None,
) -> str:
    """创建一个新的发布。

    Args:
        name: 发布名称（必填）
        version: 版本号（必填）
        project_id: 所属项目 UUID（必填）
        description: 详细描述（可选）
        target_date: 目标发布日期，格式 YYYY-MM-DD（可选）
    """
    data: dict[str, Any] = {
        "name": name,
        "version": version,
        "project_id": uuid.UUID(project_id),
    }
    if description is not None:
        data["description"] = description
    if target_date is not None:
        from datetime import date as _date
        data["target_date"] = _date.fromisoformat(target_date)

    async with get_db_session() as db:
        return await create_and_respond(
            db, Release, ReleaseResponse, data, identifier_field="name"
        )


@mcp.tool()
async def update_release(
    release_id: str,
    name: str | None = None,
    version: str | None = None,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """更新发布的字段。

    Args:
        release_id: 发布 UUID（必填）
        name: 新名称（可选）
        version: 新版本号（可选）
        description: 新描述（可选）
        status: 新状态（可选）
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if version is not None:
        data["version"] = version
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status

    async with get_db_session() as db:
        return await update_and_respond(
            db, Release, ReleaseResponse, uuid.UUID(release_id), data
        )


@mcp.tool()
async def delete_release(release_id: str) -> str:
    """删除指定发布。

    Args:
        release_id: 发布 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Release, uuid.UUID(release_id))


@mcp.tool()
async def start_release(release_id: str) -> str:
    """启动发布，将状态设为 in_progress。

    Args:
        release_id: 发布 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Release, uuid.UUID(release_id))
        if error:
            return error
        if item.status not in (ReleaseStatus.planning.value, ReleaseStatus.planning):
            return format_error("只有处于 planning 状态的发布才能启动")
        item.status = ReleaseStatus.in_progress.value
        await db.flush()
        await db.refresh(item)
        resp = ReleaseResponse.model_validate(item).model_dump()
        return (
            format_confirmation("Release", str(item.id), "启动")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


@mcp.tool()
async def generate_release_notes(release_id: str) -> str:
    """调用 AI 生成发布说明。

    Args:
        release_id: 发布 UUID
    """
    async with get_db_session() as db:
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        stmt = (
            select(Release)
            .options(selectinload(Release.items))
            .where(Release.id == uuid.UUID(release_id))
        )
        result = await db.execute(stmt)
        item = result.scalar_one_or_none()
        if item is None:
            return format_error(f"未找到 Release", "id", release_id)

        # 构建发布上下文
        context_parts = [
            f"发布名称: {item.name}",
            f"版本: {item.version}",
        ]
        if item.description:
            context_parts.append(f"描述: {item.description}")
        if item.status:
            context_parts.append(f"状态: {item.status}")

        # 收集发布条目信息
        if item.items:
            context_parts.append("\n发布条目:")
            for ri in item.items:
                context_parts.append(f"  - [{ri.status}] {ri.title}")

        release_context = "\n".join(context_parts)

        from app.ai.service import AIService
        ai = AIService()
        draft = await ai.draft_release_notes(release_context)

        # 保存发布说明
        item.release_notes = draft
        await db.flush()
        await db.refresh(item)

        resp = ReleaseResponse.model_validate(item).model_dump()
        return (
            format_confirmation("ReleaseNotes", str(item.id), "生成")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


# --- A28: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.release import Release as _Release

_register_policy("list_releases", _ToolPolicy(
    resource="releases", action="view", collection=True))
_register_policy("get_release", _ToolPolicy(
    resource="releases", action="view", project_source="object",
    model=_Release, object_id_argument="release_id"))
_register_policy("create_release", _ToolPolicy(
    resource="releases", action="create", project_source="argument"))
_register_policy("update_release", _ToolPolicy(
    resource="releases", action="edit", project_source="object",
    model=_Release, object_id_argument="release_id"))
_register_policy("delete_release", _ToolPolicy(
    resource="releases", action="delete", project_source="object",
    model=_Release, object_id_argument="release_id"))
_register_policy("start_release", _ToolPolicy(
    resource="releases", action="edit", project_source="object",
    model=_Release, object_id_argument="release_id"))
_register_policy("generate_release_notes", _ToolPolicy(
    resource="releases", action="edit", project_source="object",
    model=_Release, object_id_argument="release_id"))
