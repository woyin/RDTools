"""Notification channel and delivery models."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class NotificationChannelType(str, enum.Enum):
    in_app = "in_app"
    webhook = "webhook"
    email = "email"
    slack = "slack"


class NotificationStatus(str, enum.Enum):
    pending = "pending"
    sent = "sent"
    failed = "failed"


class NotificationChannel(BaseModelMixin, Base):
    __tablename__ = "notification_channels"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_notification_channel_project_name"),
        CheckConstraint(
            "channel_type in ('in_app', 'webhook', 'email', 'slack')",
            name="ck_notification_channel_type",
        ),
        CheckConstraint(
            "channel_type = 'in_app' or (target is not null and length(trim(target)) > 0)",
            name="ck_notification_channel_target_required",
        ),
        Index("ix_notification_channels_project_active", "project_id", "is_active"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    channel_type: Mapped[str] = mapped_column(String(50), nullable=False)
    target: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Notification(BaseModelMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            "status in ('pending', 'sent', 'failed')",
            name="ck_notification_status",
        ),
        Index("ix_notifications_project_created", "project_id", "created_at"),
        Index("ix_notifications_recipient_status", "recipient_id", "status"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    channel_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("notification_channels.id"), nullable=True, index=True
    )
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(50), default=NotificationStatus.pending.value
    )
    provider_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    mention_context: Mapped[str | None] = mapped_column(String(200), nullable=True)
    related_entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    related_entity_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    # JR-U08: in-app read state; NULL means unread.
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
