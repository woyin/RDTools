"""Notification preferences router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.notification_preference import NotificationPreference
from app.models.user import User
from app.notification_preferences.schemas import (
    NOTIFICATION_EVENT_TYPES,
    NotificationPreferenceCreate,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
)

router = APIRouter(prefix="/notification-preferences", tags=["notification-preferences"])


@router.get("/events", response_model=list[str])
async def list_event_types(
    current_user: User = Depends(get_current_user),
):
    return NOTIFICATION_EVENT_TYPES


@router.get("/", response_model=list[NotificationPreferenceResponse])
async def list_preferences(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(NotificationPreference)
        .where(NotificationPreference.user_id == current_user.id)
        .order_by(NotificationPreference.created_at.desc())
    )
    return result.scalars().all()


@router.post(
    "/",
    response_model=NotificationPreferenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_preference(
    data: NotificationPreferenceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="不能为其他用户创建通知偏好")
    preference = NotificationPreference(**data.model_dump())
    db.add(preference)
    await db.flush()
    await db.refresh(preference)
    return preference


@router.put("/{preference_id}", response_model=NotificationPreferenceResponse)
async def update_preference(
    preference_id: uuid.UUID,
    data: NotificationPreferenceUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    preference = await db.get(NotificationPreference, preference_id)
    if not preference:
        raise HTTPException(status_code=404, detail="通知偏好不存在")
    if preference.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权修改此通知偏好")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(preference, field, value)
    await db.flush()
    await db.refresh(preference)
    return preference


@router.delete("/{preference_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_preference(
    preference_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    preference = await db.get(NotificationPreference, preference_id)
    if not preference:
        raise HTTPException(status_code=404, detail="通知偏好不存在")
    if preference.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权删除此通知偏好")
    await db.delete(preference)
    await db.flush()
