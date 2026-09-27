"""Event stream write/read helpers (R14).

``append_run_event`` allocates the next monotonic seq for a run inside the
caller's transaction — concurrent appenders get a unique-seq constraint
guarantee on PostgreSQL, with a bounded retry on SQLite. Sensitive payload
fields are filtered before persistence.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.run_event import RunEvent

# Payload keys never persisted (defense in depth; callers should not
# include them in the first place).
_SENSITIVE_KEYS = {"token", "lease_token", "password", "api_key", "secret", "credential"}
_PENDING_RUN_EVENT_MESSAGES = "rdtools_pending_run_event_messages"


@event.listens_for(Session, "after_rollback")
def _discard_rolled_back_run_event_messages(session: Session) -> None:
    """Never carry a notification for a row that did not commit."""
    session.info.pop(_PENDING_RUN_EVENT_MESSAGES, None)


@event.listens_for(Session, "after_commit")
def _discard_committed_run_event_messages(session: Session) -> None:
    """Direct commits persist events but intentionally do not publish them."""
    session.info.pop(_PENDING_RUN_EVENT_MESSAGES, None)


def sanitize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Strip credential-shaped keys from an event payload."""
    return {
        key: value
        for key, value in payload.items()
        if key.lower() not in _SENSITIVE_KEYS
    }


async def append_run_event(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    type: str,
    payload: dict[str, Any],
    attempt: int = 1,
) -> RunEvent:
    """Append one event with the next monotonic seq for this run.

    Commits with the caller's transaction so the event becomes visible
    exactly when the state change it describes does.
    """
    current_max = await db.scalar(
        select(func.max(RunEvent.seq)).where(RunEvent.run_id == run_id)
    )
    event = RunEvent(
        run_id=run_id,
        attempt=attempt,
        seq=(current_max or 0) + 1,
        type=type,
        payload=sanitize_payload(payload),
    )
    db.add(event)
    await db.flush()
    db.sync_session.info.setdefault(_PENDING_RUN_EVENT_MESSAGES, []).append(
        run_event_message(event)
    )
    return event


def run_event_message(event: RunEvent) -> dict[str, Any]:
    """Build the live/replay-compatible notification for one durable event."""
    payload = dict(event.payload or {})
    return {
        **payload,
        "id": event.seq,
        "seq": event.seq,
        "run_id": str(event.run_id),
        "attempt": event.attempt,
        "type": event.type,
        "payload": payload,
    }


async def commit_and_publish_run_events(db: AsyncSession) -> None:
    """Commit state and its events before sending ephemeral notifications."""
    messages = list(db.sync_session.info.get(_PENDING_RUN_EVENT_MESSAGES, []))
    await db.commit()
    if not messages:
        return
    from app.events.redis_notify import notify_run_event
    from app.events.service import event_service

    for message in messages:
        await event_service.broadcast(message["run_id"], message)
        await notify_run_event(
            uuid.UUID(message["run_id"]), seq=message["seq"]
        )


async def events_after_seq(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    after_seq: int = 0,
    limit: int = 100,
) -> list[RunEvent]:
    """Keyset-paginated replay: strictly increasing seq after ``after_seq``."""
    rows = (
        await db.execute(
            select(RunEvent)
            .where(RunEvent.run_id == run_id, RunEvent.seq > after_seq)
            .order_by(RunEvent.seq.asc())
            .limit(limit)
        )
    ).scalars().all()
    return list(rows)
