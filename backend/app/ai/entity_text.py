"""Entity text + permission helpers for the AI router.

Per ADR 0004, routers only map HTTP: these helpers turn persisted
requirements/work items into LLM-readable text and guard project access.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.requirement import Requirement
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


async def fetch_requirement_text(db: AsyncSession, req_id: str) -> str:
    """Fetch a requirement by ID and return its text representation."""
    result = await db.execute(
        select(Requirement).where(Requirement.id == uuid.UUID(req_id))
    )
    req = result.scalar_one_or_none()
    if req:
        parts = [f"标题: {req.title}"]
        if req.description:
            parts.append(f"描述: {req.description}")
        if req.type:
            parts.append(f"类型: {req.type}")
        if req.status:
            parts.append(f"状态: {req.status}")
        if req.priority:
            parts.append(f"优先级: {req.priority}")
        if req.acceptance_criteria:
            parts.append(f"验收标准: {req.acceptance_criteria}")
        return "\n".join(parts)
    return req_id
