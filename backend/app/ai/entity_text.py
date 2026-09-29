"""Entity text + permission helpers for the AI router.

Per ADR 0004, routers only map HTTP: these helpers turn persisted
requirements/work items into LLM-readable text and guard project access.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.legacy_id_map import LegacyIdMap
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem


async def check_project(
    db: AsyncSession, user: User, project_id: str | uuid.UUID | None
) -> None:
    """Ensure the user may view the given project (no-op when project_id is None)."""
    if project_id:
        pid = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))
        await ensure_project_permission(
            db, user, pid, PermissionResource.projects, PermissionAction.view
        )


async def fetch_work_item_text(db: AsyncSession, item_id: str) -> str:
    """Fetch a work item by ID and return its text representation."""
    result = await db.execute(
        select(WorkItem).where(WorkItem.id == uuid.UUID(item_id))
    )
    wi = result.scalar_one_or_none()
    if wi:
        parts = [f"标题: {wi.title}"]
        if wi.description:
            parts.append(f"描述: {wi.description}")
        if wi.type:
            parts.append(f"类型: {wi.type}")
        if wi.status:
            parts.append(f"状态: {wi.status}")
        if wi.priority:
            parts.append(f"优先级: {wi.priority}")
        if wi.acceptance_criteria:
            parts.append(f"验收标准: {wi.acceptance_criteria}")
        if wi.due_date:
            parts.append(f"截止日期: {wi.due_date}")
        if wi.completion_percentage is not None:
            parts.append(f"完成百分比: {wi.completion_percentage}%")
        return "\n".join(parts)
    return item_id


async def resolve_requirement_work_item_id(
    db: AsyncSession, req_id: str
) -> uuid.UUID | None:
    """Resolve a requirement reference to its work item id (JR-M08).

    Accepts a work item id directly, or a pre-merge requirement id resolved
    through legacy_id_map.
    """
    try:
        rid = uuid.UUID(req_id)
    except ValueError:
        return None
    item_id = await db.scalar(select(WorkItem.id).where(WorkItem.id == rid))
    if item_id:
        return item_id
    return await db.scalar(
        select(LegacyIdMap.work_item_id).where(
            LegacyIdMap.entity_type == "requirement",
            LegacyIdMap.legacy_id == rid,
        )
    )


async def fetch_requirement_text(db: AsyncSession, req_id: str) -> str:
    """Fetch a requirement (post-merge: a requirement-kind work item) and
    return its text representation."""
    item_id = await resolve_requirement_work_item_id(db, req_id)
    if item_id is None:
        return req_id
    result = await db.execute(select(WorkItem).where(WorkItem.id == item_id))
    wi = result.scalar_one_or_none()
    if wi:
        parts = [f"标题: {wi.title}"]
        if wi.description:
            parts.append(f"描述: {wi.description}")
        if wi.requirement_kind:
            parts.append(f"类型: {wi.requirement_kind}")
        if wi.status:
            parts.append(f"状态: {wi.status}")
        if wi.priority:
            parts.append(f"优先级: {wi.priority}")
        if wi.acceptance_criteria:
            parts.append(f"验收标准: {wi.acceptance_criteria}")
        return "\n".join(parts)
    return req_id
