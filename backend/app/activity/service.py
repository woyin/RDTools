"""Activity logging service."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import ActivityLog


async def log_activity(
    db: AsyncSession,
    user_id: uuid.UUID,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID,
    entity_title: str,
    project_id: uuid.UUID | None = None,
    details: str | None = None,
) -> ActivityLog:
    activity = ActivityLog(
        project_id=project_id,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        entity_title=entity_title,
        details=details,
    )
    db.add(activity)
    return activity
