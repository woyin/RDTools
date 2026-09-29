"""Notification schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.notification import NotificationChannelType, NotificationStatus


class NotificationChannelCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    channel_type: NotificationChannelType = NotificationChannelType.in_app
    target: str | None = None
    is_active: bool = True


class NotificationChannelUpdate(BaseModel):
    name: str | None = None
    channel_type: NotificationChannelType | None = None
    target: str | None = None
    is_active: bool | None = None


class NotificationChannelResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    channel_type: NotificationChannelType
    target: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class NotificationCreate(BaseModel):
    project_id: uuid.UUID
    channel_id: uuid.UUID | None = None
    recipient_id: uuid.UUID | None = None
    title: str
    message: str


class NotificationResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    channel_id: uuid.UUID | None = None
    recipient_id: uuid.UUID | None = None
    title: str
    message: str
    status: NotificationStatus
    provider_response: str | None = None
    sent_at: datetime | None = None
    read_at: datetime | None = None
    related_entity_type: str | None = None
    related_entity_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
