"""Email outbox: durable queue for notification emails (JR-U09).

Rows are written in the same transaction as the triggering notification and
drained asynchronously by the outbox worker, so no SMTP call ever happens on
the request path.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class EmailOutboxStatus(str, enum.Enum):
    pending = "pending"
    sent = "sent"
    failed = "failed"


class EmailOutbox(BaseModelMixin, Base):
    __tablename__ = "email_outbox"
    __table_args__ = (
        CheckConstraint(
            "status in ('pending', 'sent', 'failed')",
            name="ck_email_outbox_status",
        ),
        Index("ix_email_outbox_due", "status", "next_attempt_at"),
    )

    notification_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("notifications.id", ondelete="SET NULL"), nullable=True
    )
    recipient: Mapped[str] = mapped_column(String(320), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EmailOutboxStatus.pending.value
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
