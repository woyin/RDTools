"""Real-time event streaming API endpoints (Phase 3)."""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.user import User
from app.models.permission import PermissionAction, PermissionResource

from app.events.service import event_service

router = APIRouter(prefix="/events", tags=["实时事件"])


@router.get("/projects/{project_id}/stream")
async def stream_events(
    project_id: uuid.UUID,
    request: Request,
    _user: User = Depends(get_current_user),
):
    """SSE endpoint for real-time project activity stream.

    Usage: `EventSource('/api/v1/events/projects/{project_id}/stream')`
    """

    async def event_generator():
        # Send recent events first
        # Note: we can't easily get db session in generator, so just subscribe
        async for event in event_service.subscribe(str(project_id)):
            if await request.is_disconnected():
                await event_service.broadcast(
                    str(project_id), {"type": "disconnect"}
                )
                break
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # nginx
        },
    )


@router.get("/projects/{project_id}/recent")
async def get_recent_events(
    project_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[dict]:
    """Get recent activity events for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    return await event_service.get_recent_events(db, str(project_id), limit=limit)
