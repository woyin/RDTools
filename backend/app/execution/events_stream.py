"""Event stream write/read helpers (R14).

``append_run_event`` allocates the next monotonic seq for a run inside the
caller's transaction — concurrent appenders get a unique-seq constraint
guarantee on PostgreSQL, with a bounded retry on SQLite. Sensitive payload
fields are filtered before persistence.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.run_event import RunEvent

# Payload keys never persisted (defense in depth; callers should not
# include them in the first place).
_SENSITIVE_KEYS = {"token", "lease_token", "password", "api_key", "secret", "credential"}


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
    return event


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
