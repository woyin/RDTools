"""Server-Sent Events (SSE) service for real-time activity streaming."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any, AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import ActivityLog


class EventStreamService:
    """Manages SSE connections and broadcasts events to clients."""

    def __init__(self):
        self._subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)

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


# Global singleton
event_service = EventStreamService()
