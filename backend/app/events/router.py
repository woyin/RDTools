"""Real-time event streaming API endpoints (Phase 3)."""

from __future__ import annotations

import asyncio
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
from app.execution.events_stream import events_after_seq, run_event_message

router = APIRouter(prefix="/events", tags=["实时事件"])


@router.get("/runs/{run_id}/replay")
async def replay_run_events(
    run_id: uuid.UUID,
    after_seq: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Authorized cursor replay of a run's durable event stream (R15).

    Returns {events: [...], last_seq, has_more}; events carry stable seq as
    the event ID so clients dedupe and resume with after_seq/Last-Event-ID.
    An over-old cursor is signaled via has_more + earliest_seq so the client
    re-fetches the state snapshot instead of replaying from scratch.
    """
    from app.ai.agents.service import AgentService
    from app.ai.agents.router import ensure_run_visible
    from fastapi import HTTPException

    run = await AgentService(db).get_run(run_id)
    if run is not None:
        await ensure_run_visible(db, current_user, run)
    else:
        from app.code_agent.router import _authorize_run
        from app.code_agent.service import CodeAgentError, CodeAgentService

        try:
            coding_run = await CodeAgentService(db).get_run(run_id)
        except CodeAgentError:
            raise HTTPException(status_code=404, detail="Run not found") from None
        await _authorize_run(db, current_user, coding_run)

    events = await events_after_seq(db, run_id=run_id, after_seq=after_seq, limit=limit)
    has_more = len(events) == limit
    return {
        "events": [run_event_message(event) for event in events],
        "last_seq": events[-1].seq if events else after_seq,
        "has_more": has_more,
        "earliest_seq": events[0].seq if events else None,
    }


@router.get("/projects/{project_id}/stream")
async def stream_events(
    project_id: uuid.UUID,
    request: Request,
    after: str | None = Query(None, description="Project event sequence to resume from"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """SSE endpoint for the durable project activity stream (JR-U10).

    Visibility is enforced before the first byte: a user without project
    view access is rejected instead of silently receiving no events.
    Events carry ``id:`` cursor lines; EventSource reconnects resend them
    as ``Last-Event-ID`` so a reconnect never loses events.
    Usage: `EventSource('/api/v1/events/projects/{project_id}/stream?token=...')`
    """
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )

    # Explicit query parameter wins; otherwise resume from Last-Event-ID.
    cursor = after or request.headers.get("last-event-id") or None

    async def event_generator():
        try:
            async for event in event_service.subscribe_project_events(
                str(project_id), after_cursor=cursor
            ):
                if await request.is_disconnected():
                    return
                if event is None:  # idle keepalive sentinel
                    yield ": keepalive\n\n"
                    continue
                yield (
                    f"id: {event['id']}\n"
                    f"event: {event.get('type') or 'message'}\n"
                    f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                )
        except asyncio.CancelledError:
            raise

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
