"""Server-Sent Events (SSE) service for real-time activity streaming."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from collections import defaultdict
from typing import Any, AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import ActivityLog


class EventStreamService:
    """Manages SSE connections and broadcasts events to clients."""

    def __init__(
        self,
        *,
        session_factory=None,
        run_event_poll_seconds: float = 1.0,
        redis_wait_seconds: float = 0.75,
    ):
        if run_event_poll_seconds <= 0 or redis_wait_seconds <= 0:
            raise ValueError("event stream wait intervals must be positive")
        self._subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self._session_factory = session_factory
        self._run_event_poll_seconds = run_event_poll_seconds
        self._redis_wait_seconds = redis_wait_seconds

    async def subscribe(self, project_id: str) -> AsyncGenerator[dict, None]:
        """Subscribe to events for a project. Yields SSE-formatted events."""
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers[project_id].append(queue)
        try:
            while True:
                event = await queue.get()
                yield event
                if event.get("type") == "disconnect":
                    break
        finally:
            self._subscribers[project_id].remove(queue)
            if not self._subscribers[project_id]:
                del self._subscribers[project_id]

    async def broadcast(self, project_id: str, event: dict) -> None:
        """Broadcast an event to all subscribers of a project."""
        for queue in self._subscribers.get(project_id, []):
            await queue.put(event)

    async def subscribe_run_events(
        self,
        run_id: uuid.UUID,
        *,
        after_seq: int = 0,
        disconnect_check: Callable[[], Awaitable[bool]] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Replay durable run events and use Redis only to wake the DB reader."""
        if after_seq < 0:
            raise ValueError("after_seq must be nonnegative")
        from app.core.database import async_session
        from app.events.redis_notify import close_run_hints, subscribe_run_hints
        from app.execution.events_stream import run_event_message

        session_factory = self._session_factory or async_session
        pubsub = await subscribe_run_hints(run_id)
        cursor = after_seq
        terminal_types = {"done", "error", "cancelled", "timed_out"}
        try:
            while True:
                if await _disconnected(disconnect_check):
                    return
                events, run_is_terminal = await self._fetch_run_batch(
                    session_factory, run_id=run_id, after_seq=cursor
                )
                if events:
                    for event in events:
                        cursor = event.seq
                        yield run_event_message(event)
                        if event.type in terminal_types:
                            return
                    continue
                if run_is_terminal:
                    return

                # Sleep briefly or block on a Redis hint; a consumed hint
                # channel is closed and dropped so the next loop falls back to
                # polling until a fresh subscription is needed.
                pubsub = await self._wait_for_run_wakeup(pubsub, run_id)
        finally:
            if pubsub is not None:
                await close_run_hints(pubsub)

    async def _fetch_run_batch(
        self, session_factory: Any, *, run_id: uuid.UUID, after_seq: int
    ) -> tuple[list[Any], bool]:
        """Read one durable event batch plus the terminal-run fallback flag."""
        from app.execution.events_stream import events_after_seq

        async with session_factory() as db:
            events = await events_after_seq(db, run_id=run_id, after_seq=after_seq)
            run_is_terminal = not events and await _run_is_terminal(db, run_id)
        return events, run_is_terminal

    async def _wait_for_run_wakeup(self, pubsub: Any, run_id: uuid.UUID) -> Any:
        """Block for a Redis run hint, or poll while no subscription is open.

        A consumed hint channel is closed and dropped, so the returned value
        is None and the caller polls until a fresh subscription is needed.
        """
        from app.events.redis_notify import close_run_hints, wait_for_run_hint

        if pubsub is None:
            await asyncio.sleep(self._run_event_poll_seconds)
            return None
        hint = await wait_for_run_hint(
            pubsub, run_id=run_id, timeout=self._redis_wait_seconds
        )
        if hint is None:
            await close_run_hints(pubsub)
            return None
        return pubsub

    async def subscribe_project_events(
        self,
        project_id: str,
        *,
        after_cursor: str | None = None,
        disconnect_check: Callable[[], Awaitable[bool]] | None = None,
        idle_timeout: float = 15.0,
    ) -> AsyncGenerator[dict[str, Any] | None, None]:
        """Replay durable project events and use Redis only to wake the DB reader (JR-U10).

        ``after_cursor`` is the commit-visible project sequence handed back via
        SSE ``id:`` lines; EventSource reconnects send it as ``Last-Event-ID``.
        Yields ``None`` when ``idle_timeout`` elapses without an event so the
        SSE layer can emit a keepalive comment instead of cancelling the
        generator (cancelling ``__anext__`` would close it).
        """
        import time as _time

        from app.core.database import async_session

        session_factory = self._session_factory or async_session
        from app.events.project_stream import (
            activity_after_cursor,
            project_event_message,
        )
        from app.events.redis_notify import (
            close_project_hints,
            subscribe_project_hints,
            wait_for_project_hint,
        )

        cursor = after_cursor
        pubsub = await subscribe_project_hints(uuid.UUID(project_id))
        try:
            idle_deadline = _time.monotonic() + idle_timeout
            while True:
                if disconnect_check is not None and await disconnect_check():
                    return
                async with session_factory() as db:
                    activities = await activity_after_cursor(
                        db, project_id=project_id, after_cursor=cursor
                    )
                if activities:
                    for activity in activities:
                        message = project_event_message(activity)
                        cursor = message["id"]
                        yield message
                    idle_deadline = _time.monotonic() + idle_timeout
                    continue

                remaining = idle_deadline - _time.monotonic()
                if remaining <= 0:
                    yield None
                    idle_deadline = _time.monotonic() + idle_timeout
                    continue

                wait_slice = min(remaining, self._redis_wait_seconds)
                if pubsub is None:
                    await asyncio.sleep(min(wait_slice, self._run_event_poll_seconds))
                    continue
                hint = await wait_for_project_hint(
                    pubsub, project_id=uuid.UUID(project_id), timeout=wait_slice
                )
                if hint is None:
                    await close_project_hints(pubsub)
                    pubsub = None
        finally:
            if pubsub is not None:
                await close_project_hints(pubsub)

    async def get_recent_events(
        self, db: AsyncSession, project_id: str, limit: int = 50
    ) -> list[dict]:
        """Fetch recent activity events for a project."""
        from sqlalchemy import select

        stmt = (
            select(ActivityLog)
            .where(ActivityLog.project_id == project_id)
            .order_by(ActivityLog.created_at.desc())
            .limit(limit)
        )
        result = await db.execute(stmt)
        logs = result.scalars().all()

        events = []
        for log in logs:
            events.append(
                {
                    "id": str(log.id),
                    "type": "activity",
                    "action": log.action,
                    "entity_type": log.entity_type,
                    "entity_id": str(log.entity_id) if log.entity_id else None,
                    "user_id": str(log.user_id) if log.user_id else None,
                    "details": log.details,
                    "created_at": log.created_at.isoformat() if log.created_at else None,
                }
            )
        return list(reversed(events))  # oldest first for streaming


async def _disconnected(
    disconnect_check: Callable[[], Awaitable[bool]] | None,
) -> bool:
    """Whether the client asked to stop and the stream must end."""
    return disconnect_check is not None and await disconnect_check()


async def _run_is_terminal(db: AsyncSession, run_id: uuid.UUID) -> bool:
    """End streams for old terminal runs that predate durable event rows."""
    from sqlalchemy import select

    from app.models.agent_run import AgentRun
    from app.models.coding_agent_run import CodingAgentRun

    agent_status = await db.scalar(select(AgentRun.status).where(AgentRun.id == run_id))
    if agent_status is not None:
        return agent_status in {"completed", "failed", "cancelled", "awaiting_approval"}
    coding_status = await db.scalar(
        select(CodingAgentRun.status).where(CodingAgentRun.id == run_id)
    )
    return coding_status in {"completed", "failed", "cancelled", "timed_out"}


# Global singleton
event_service = EventStreamService()
