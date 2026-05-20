"""Notification preference Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


NOTIFICATION_EVENT_TYPES = [
    "work_item.created",
    "work_item.updated",
    "work_item.assigned",
    "work_item.status_changed",
    "comment.added",
    "mention.added",
    "issue.created",
    "issue.resolved",
    "release.published",
    "sprint.started",
    "sprint.ended",
    "test_run.completed",
    "approval.requested",
    "approval.approved",
    "approval.rejected",
]


class NotificationPreferenceCreate(BaseModel):
    user_id: uuid.UUID
    event_type: str
    channels: str | None = None
    project_id: uuid.UUID | None = None
    enabled: bool = True


class NotificationPreferenceUpdate(BaseModel):
    channels: str | None = None
    enabled: bool | None = None


class NotificationPreferenceResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    event_type: str
    channels: str | None = None
    project_id: uuid.UUID | None = None
    enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
