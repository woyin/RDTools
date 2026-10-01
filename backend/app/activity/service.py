"""Activity logging service."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import ActivityLog
from app.models.project import Project
from app.core.observability.logging import get_logger

logger = get_logger("app.activity.service")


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
    if project_id is not None:
        from sqlalchemy import update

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
    logger.debug("Activity logged: action=%s entity_type=%s entity_id=%s", action, entity_type, entity_id)
    return activity
