"""Delivery webhook event ledger model (P12).

Persists verified external deliveries (GitHub, GitLab, CI) and deduplicates
them based on (integration_id, delivery_id) unique constraint.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import TimezoneAwareModelMixin
from app.models.integration import Integration


class DeliveryWebhookEvent(TimezoneAwareModelMixin, Base):
    __tablename__ = "delivery_webhook_events"
    __table_args__ = (
        UniqueConstraint("integration_id", "delivery_id", name="uq_delivery_webhook_events_id"),
        Index("ix_delivery_webhook_events_status_available", "status", "available_at"),
        Index("ix_delivery_webhook_events_status_lease", "status", "lease_expires_at"),
        Index("ix_delivery_webhook_events_payload_expires", "payload_expires_at"),
        CheckConstraint(
            "status in ('received', 'processing', 'processed', 'retryable', 'dead_letter')",
            name="ck_delivery_webhook_events_status",
        ),
    )

    integration_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="received", server_default="received",
    )
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payload_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    integration: Mapped["Integration"] = relationship(lazy="selectin")
