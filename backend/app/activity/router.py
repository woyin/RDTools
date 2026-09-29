"""Activities router: list recent activity logs."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity.schemas import ActivityResponse
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.activity import ActivityLog
from app.models.user import User

router = APIRouter(prefix="/activities", tags=["activities"])


def _to_response(activity: ActivityLog) -> ActivityResponse:
    return ActivityResponse(
        id=activity.id,
        project_id=activity.project_id,
        user_id=activity.user_id,
        action=activity.action,
        entity_type=activity.entity_type,
        entity_id=activity.entity_id,
        entity_title=activity.entity_title,
        details=activity.details,
        created_at=activity.created_at,
        user_name=activity.user.full_name or activity.user.username
        if activity.user
        else None,
    )


@router.get("/", response_model=list[ActivityResponse])
async def list_activities(
    project_id: uuid.UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    entity_type: str | None = Query(None, max_length=100),
    entity_id: uuid.UUID | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.analytics, PermissionAction.view,
    )
    query = (
        select(ActivityLog)
        .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
        .offset(offset)
        .limit(limit)
    )
    if project_id:
        query = query.where(ActivityLog.project_id == project_id)
    # JR-U01: entity-scoped history for the work item detail page.
    if entity_type is not None:
        query = query.where(ActivityLog.entity_type == entity_type)
    if entity_id is not None:
        query = query.where(ActivityLog.entity_id == entity_id)
    result = await db.execute(query)
    return [_to_response(a) for a in result.scalars().all()]
