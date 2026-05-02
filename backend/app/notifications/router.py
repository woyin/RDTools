"""Notification router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.notification import Notification, NotificationChannel
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.notifications.schemas import (
    NotificationChannelCreate,
    NotificationChannelResponse,
    NotificationChannelUpdate,
    NotificationCreate,
    NotificationResponse,
)
from app.notifications.service import create_notification

router = APIRouter(prefix="/notifications", tags=["通知管理"])


@router.get("/channels", response_model=list[NotificationChannelResponse])
async def list_channels(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.settings, PermissionAction.view
    )
    result = await db.execute(
        select(NotificationChannel).where(NotificationChannel.project_id == project_id)
    )
    return result.scalars().all()


@router.post("/channels", response_model=NotificationChannelResponse, status_code=status.HTTP_201_CREATED)
async def create_channel(
    data: NotificationChannelCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id, PermissionResource.settings, PermissionAction.administer
    )
    channel = NotificationChannel(**data.model_dump())
    db.add(channel)
    await db.flush()
    await db.refresh(channel)
    return channel


@router.put("/channels/{channel_id}", response_model=NotificationChannelResponse)
async def update_channel(
    channel_id: uuid.UUID,
    data: NotificationChannelUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    channel = await db.get(NotificationChannel, channel_id)
    if not channel:
        raise HTTPException(status_code=404, detail="通知渠道不存在")
    await ensure_project_permission(
        db, current_user, channel.project_id, PermissionResource.settings, PermissionAction.administer
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(channel, field, value)
    await db.flush()
    await db.refresh(channel)
    return channel


@router.get("/", response_model=list[NotificationResponse])
async def list_notifications(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.analytics, PermissionAction.view
    )
    result = await db.execute(
        select(Notification)
        .where(Notification.project_id == project_id)
        .order_by(Notification.created_at.desc())
    )
    return result.scalars().all()


@router.post("/", response_model=NotificationResponse, status_code=status.HTTP_201_CREATED)
async def send_notification(
    data: NotificationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id, PermissionResource.settings, PermissionAction.administer
    )
    notification = await create_notification(
        db,
        data.project_id,
        data.title,
        data.message,
        data.recipient_id,
        data.channel_id,
    )
    await db.refresh(notification)
    return notification
