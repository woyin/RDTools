"""F2: Markdown task book export (read-only, no audit).

Mounted by the route-registration task; this module only owns the endpoint so
the integration owner keeps ``app/main.py``.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.work_items.access import WorkItemPrincipal, get_visible_work_item
from app.work_items.task_book import render_task_book

router = APIRouter(prefix="/work-items", tags=["统一事项池"])


@router.get("/{work_item_id}/task-book")
async def export_task_book(
    work_item_id: uuid.UUID,
    revision: int | None = Query(default=None, ge=1),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """Export one work item as Markdown at exactly one revision.

    An item the principal may not see answers 404 (never 403): the export is
    read-only, so it must not reveal that the item exists. A mismatched
    ``?revision`` answers 409 so the client refreshes instead of exporting a
    stale view. Nothing is written: no audit row, no AI usage.
    """
    principal = WorkItemPrincipal.from_request(user)
    try:
        work_item = await get_visible_work_item(db, principal, work_item_id)
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail="事项不存在") from exc

    if revision is not None and revision != work_item.revision:
        raise HTTPException(
            status_code=409,
            detail="导出要求的版本与当前不一致，请刷新后重试",
        )

    return Response(
        content=await render_task_book(db, work_item),
        media_type="text/markdown; charset=utf-8",
    )
