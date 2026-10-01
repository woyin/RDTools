"""Read-only, project-scoped tools available to the AI assistant."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.sprint import Sprint
from app.models.user import User
from app.models.work_item import WorkItem
from app.search.rql import RqlError, compile_rql, parse
from app.sprint_reports.service import SprintReportService
from app.work_items.access import (
    WorkItemPrincipal,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items.keys import resolve_work_item_key


_TOOLS = {"search_work_items", "read_work_item", "sprint_summary"}


def _item_summary(item: WorkItem) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "key": item.key,
        "title": item.title,
        "type": item.type,
        "status": item.status,
        "priority": item.priority,
        "story_points": item.story_points,
        "due_date": item.due_date.isoformat() if item.due_date else None,
        "owner_id": str(item.owner_id) if item.owner_id else None,
    }


async def execute_assistant_read_tool(
    db: AsyncSession,
    *,
    user: User,
    project_id: uuid.UUID,
    tool: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Execute one allow-listed read tool without widening the caller's scope."""
    if tool not in _TOOLS:
        raise HTTPException(
            status_code=502, detail={"code": "ai_assistant_tool_not_allowed"}
        )
    await ensure_project_permission(
        db, user, project_id, PermissionResource.projects, PermissionAction.view,
    )
    principal = WorkItemPrincipal.from_request(user)
    principal._ensure_scope_allows_project(project_id)

    if tool == "search_work_items":
        rql = arguments.get("rql")
        if not isinstance(rql, str) or not rql.strip() or len(rql) > 2000:
            raise HTTPException(
                status_code=502, detail={"code": "ai_assistant_invalid_tool_arguments"}
            )
        try:
            statement = compile_rql(parse(rql), user).where(
                WorkItem.project_id == project_id
            )
        except RqlError:
            raise HTTPException(
                status_code=502, detail={"code": "ai_assistant_invalid_tool_query"}
            ) from None
        visible = visible_work_items_query(
            principal, project_id=project_id, limit=None,
        ).order_by(None)
        statement = statement.where(WorkItem.id.in_(select(visible.subquery().c.id)))
        items = list((await db.scalars(statement.limit(50))).all())
        return {
            "tool": tool,
            "rql": rql,
            "items": [_item_summary(item) for item in items],
            "truncated": len(items) == 50,
        }

    if tool == "read_work_item":
        key = arguments.get("key")
        if not isinstance(key, str) or len(key) > 100:
            raise HTTPException(
                status_code=502, detail={"code": "ai_assistant_invalid_tool_arguments"}
            )
        item = await resolve_work_item_key(db, key)
        if item is None or item.project_id != project_id:
            raise HTTPException(status_code=404, detail="项目事项不存在")
        item = await get_visible_work_item(
            db, principal, item.id, PermissionAction.view,
        )
        return {"tool": tool, "item": _item_summary(item)}

    raw_sprint_id = arguments.get("sprint_id")
    try:
        sprint_id = uuid.UUID(str(raw_sprint_id))
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=502, detail={"code": "ai_assistant_invalid_tool_arguments"}
        ) from None
    await ensure_project_permission(
        db, user, project_id, PermissionResource.sprints, PermissionAction.view,
    )
    sprint = await db.get(Sprint, sprint_id)
    if sprint is None or sprint.project_id != project_id:
        raise HTTPException(status_code=404, detail="项目迭代不存在")
    service = SprintReportService(db)
    burndown = await service.get_burndown(sprint_id)
    flow = await service.get_cumulative_flow(sprint_id)
    return {
        "tool": tool,
        "sprint_id": str(sprint.id),
        "sprint_name": sprint.name,
        "burndown": burndown.model_dump(mode="json"),
        "cumulative_flow": flow.model_dump(mode="json"),
    }
