"""Time tracking router."""

import uuid
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.time_log import TimeLog
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem
from app.time_logs.schemas import (
    TimeLogCreate,
    TimeLogResponse,
    TimeLogUpdate,
    TimeSummary,
)

router = APIRouter(prefix="/time-logs", tags=["工时记录"])

async def _work_item_project_id(db: AsyncSession, work_item_id: uuid.UUID) -> uuid.UUID:
    result = await db.execute(select(WorkItem.project_id).where(WorkItem.id == work_item_id))
    pid = result.scalar_one_or_none()
    if pid is None:
        raise HTTPException(status_code=404, detail="工作项不存在")
    return pid


@router.post("/", response_model=TimeLogResponse, status_code=status.HTTP_201_CREATED)
async def create_time_log(
    data: TimeLogCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _work_item_project_id(db, data.work_item_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.edit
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
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(TimeLog).order_by(TimeLog.logged_date.desc())
    if work_item_id:
        query = query.where(TimeLog.work_item_id == work_item_id)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/summary", response_model=TimeSummary)
async def get_time_summary(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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
    if log.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="只能修改自己的工时记录")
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
    if log.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="只能删除自己的工时记录")
    await db.delete(log)
    await db.flush()
    return None
