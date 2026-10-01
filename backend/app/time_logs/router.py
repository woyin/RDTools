"""Time tracking router."""

import uuid
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.time_log import TimeLog
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal, get_visible_work_item
from app.work_items.access import visible_work_items_query
from app.time_logs.schemas import (
    TimeLogCreate,
    TimeLogResponse,
    TimeLogUpdate,
    TimeSummary,
)

router = APIRouter(prefix="/time-logs", tags=["工时记录"])


async def _visible_work_item_ids(db: AsyncSession, current_user: User):
    """Select only work items visible to this user and API-key scope."""
    query = visible_work_items_query(
        WorkItemPrincipal.from_request(current_user), limit=None
    )
    return query.with_only_columns(WorkItem.id).order_by(None)


async def _authorize_log_mutation(
    db: AsyncSession,
    current_user: User,
    log: TimeLog,
    *,
    action: PermissionAction,
    operation: str,
) -> None:
    await get_visible_work_item(
        db,
        WorkItemPrincipal.from_request(current_user),
        log.work_item_id,
        action,
    )
    if log.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail=f"只能{operation}自己的工时记录")


@router.post("/", response_model=TimeLogResponse, status_code=status.HTTP_201_CREATED)
async def create_time_log(
    data: TimeLogCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await get_visible_work_item(
        db,
        WorkItemPrincipal.from_request(current_user),
        data.work_item_id,
        PermissionAction.edit,
    )
    log = TimeLog(
        work_item_id=data.work_item_id,
        user_id=current_user.id,
        hours=data.hours,
        logged_date=data.logged_date,
        description=data.description,
        activity_type=data.activity_type.value,
    )
    db.add(log)
    await db.flush()
    await db.refresh(log)
    return log


@router.get("/", response_model=list[TimeLogResponse])
async def list_time_logs(
    work_item_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期")
    query = select(TimeLog).where(
        TimeLog.work_item_id.in_(await _visible_work_item_ids(db, current_user))
    )
    if work_item_id:
        await get_visible_work_item(
            db,
            WorkItemPrincipal.from_request(current_user),
            work_item_id,
            PermissionAction.view,
        )
        query = query.where(TimeLog.work_item_id == work_item_id)
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.work_items,
            PermissionAction.view,
        )
        query = query.where(WorkItem.project_id == project_id).join(
            WorkItem, WorkItem.id == TimeLog.work_item_id
        )
    if user_id:
        query = query.where(TimeLog.user_id == user_id)
    if date_from:
        query = query.where(TimeLog.logged_date >= date_from)
    if date_to:
        query = query.where(TimeLog.logged_date <= date_to)
    query = query.order_by(TimeLog.logged_date.desc(), TimeLog.created_at.desc())
    query = query.offset(offset).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/summary", response_model=TimeSummary)
async def get_time_summary(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await get_visible_work_item(
        db,
        WorkItemPrincipal.from_request(current_user),
        work_item_id,
        PermissionAction.view,
    )
    result = await db.execute(
        select(TimeLog).where(TimeLog.work_item_id == work_item_id)
    )
    logs = result.scalars().all()

    total_hours = 0.0
    by_activity: dict[str, float] = defaultdict(float)
    for log in logs:
        total_hours += log.hours
        by_activity[log.activity_type] = by_activity.get(log.activity_type, 0.0) + log.hours

    return TimeSummary(
        work_item_id=work_item_id,
        total_hours=total_hours,
        entry_count=len(logs),
        by_activity=dict(by_activity),
    )


@router.put("/{log_id}", response_model=TimeLogResponse)
async def update_time_log(
    log_id: uuid.UUID,
    data: TimeLogUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TimeLog).where(TimeLog.id == log_id))
    log = result.scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="工时记录不存在")
    await _authorize_log_mutation(
        db, current_user, log, action=PermissionAction.edit, operation="修改"
    )
    update_data = data.model_dump(exclude_unset=True)
    if "activity_type" in update_data and update_data["activity_type"] is not None:
        update_data["activity_type"] = update_data["activity_type"].value
    for attr, value in update_data.items():
        setattr(log, attr, value)
    await db.flush()
    await db.refresh(log)
    return log


@router.delete("/{log_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_time_log(
    log_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TimeLog).where(TimeLog.id == log_id))
    log = result.scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="工时记录不存在")
    # A member's edit grant covers deleting their own entry; ownership is
    # checked by _authorize_log_mutation. Project-level deletion remains
    # restricted for work items themselves.
    await _authorize_log_mutation(
        db, current_user, log, action=PermissionAction.edit, operation="删除"
    )
    await db.delete(log)
    await db.flush()
    return None
