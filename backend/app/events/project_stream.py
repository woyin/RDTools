"""JR-U10: durable project event stream backed by ActivityLog.

The database is the source of truth; Redis hints only wake DB readers. A
project-scoped sequence allocated while updating the Project row serializes
concurrent writers until commit, making Last-Event-ID replay gap-free.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.activity import ActivityLog
from app.models.project import Project

_PENDING_PROJECT_EVENT_MESSAGES = "rdtools_pending_project_event_messages"
_PUBLISH_TASKS: set[asyncio.Task] = set()


def encode_cursor(activity: ActivityLog) -> str:
    """Encode the commit-visible project sequence as the SSE resume cursor."""
    return str(activity.project_sequence or 0)


def _parse_cursor(cursor: str | None) -> int | uuid.UUID | None:
    """Accept sequence cursors and legacy timestamp|UUID cursors."""
    if not cursor:
        return None
    try:
        sequence = int(cursor)
        return sequence if sequence >= 0 else None
    except (ValueError, TypeError):
        pass
    try:
        _created_text, _, raw_id = cursor.rpartition("|")
        return uuid.UUID(raw_id)
    except (ValueError, TypeError):
        return None


def project_event_message(activity: ActivityLog) -> dict[str, Any]:
    """Build the live/replay-compatible payload for one durable event."""
    return {
        "id": encode_cursor(activity),
        "type": activity.entity_type,
        "action": activity.action,
        "entity_type": activity.entity_type,
        "entity_id": str(activity.entity_id),
        "entity_title": activity.entity_title,
        "project_id": str(activity.project_id) if activity.project_id else None,
        "user_id": str(activity.user_id) if activity.user_id else None,
        "details": activity.details,
        "created_at": activity.created_at.isoformat() if activity.created_at else None,
    }


async def append_project_event(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID,
    entity_title: str = "",
    details: str | None = None,
) -> ActivityLog:
    """Persist event in the caller's transaction; publish only after commit.

    For project events the row update holds a write lock through transaction
    end. Competing writers therefore cannot expose a lower sequence after a
    higher cursor has been delivered. The state change and event stay atomic.
    """
    activity = ActivityLog(
        project_id=project_id,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        entity_title=entity_title,
        details=details,
        # ActivityLog inherits the repository's naive UTC timestamps. Normalize
        # explicitly so asyncpg accepts this value and readers do not mix zones.
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )
    if project_id is not None:
        # Flush pending ORM changes before the atomic counter update. Otherwise
        # a stale Project instance in the identity map can later overwrite the
        # returned sequence when unrelated objects are flushed.
        await db.flush()
        sequence = await db.scalar(
            update(Project)
            .where(Project.id == project_id)
            .values(event_sequence=Project.event_sequence + 1)
            .returning(Project.event_sequence)
            .execution_options(synchronize_session=False)
        )
        activity.project_sequence = int(sequence or 1)
    else:
        activity.project_sequence = None
    db.add(activity)
    await db.flush()
    if project_id is not None:
        db.sync_session.info.setdefault(_PENDING_PROJECT_EVENT_MESSAGES, []).append(
            (str(project_id), project_event_message(activity))
        )
    return activity


async def activity_after_cursor(
    db: AsyncSession,
    *,
    project_id: str,
    after_cursor: str | None,
    limit: int = 200,
) -> list[ActivityLog]:
    """Replay durable events strictly after a commit-visible sequence."""
    project_uuid = uuid.UUID(project_id)
    stmt = (
        select(ActivityLog)
        .where(ActivityLog.project_id == project_uuid)
        .order_by(ActivityLog.project_sequence.asc(), ActivityLog.created_at.asc())
        .limit(limit)
    )
    parsed = _parse_cursor(after_cursor)
    if isinstance(parsed, int):
        stmt = stmt.where(ActivityLog.project_sequence > parsed)
    elif isinstance(parsed, uuid.UUID):
        # Compatibility for a cursor issued before the sequence migration.
        legacy_sequence = await db.scalar(
            select(ActivityLog.project_sequence).where(
                ActivityLog.project_id == project_uuid, ActivityLog.id == parsed
            )
        )
        if legacy_sequence is not None:
            stmt = stmt.where(ActivityLog.project_sequence > legacy_sequence)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def _broadcast_pending(messages: list[tuple[str, dict[str, Any]]]) -> None:
    """Fire-and-forget: in-memory fanout + Redis wake hint per project."""
    from app.events.redis_notify import notify_project_event
    from app.events.service import event_service

    for project_key, message in messages:
        try:
            await event_service.broadcast(project_key, message)
        except Exception:  # noqa: BLE001 - live fanout must never break writes
            pass
        try:
            await notify_project_event(uuid.UUID(project_key))
        except Exception:  # noqa: BLE001
            pass


def _discard_rolled_back_project_events(session: Session, *_args: Any) -> None:
    """Never carry a notification for a row that did not commit."""
    session.info.pop(_PENDING_PROJECT_EVENT_MESSAGES, None)


def _after_commit(session: Session, *_args: Any) -> None:
    messages = session.info.pop(_PENDING_PROJECT_EVENT_MESSAGES, None)
    if not messages:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # pragma: no cover - sync commit outside a loop
        return
    task = loop.create_task(_broadcast_pending(list(messages)))
    _PUBLISH_TASKS.add(task)
    task.add_done_callback(_PUBLISH_TASKS.discard)


event.listen(Session, "after_rollback", _discard_rolled_back_project_events)
event.listen(Session, "after_commit", _after_commit)
