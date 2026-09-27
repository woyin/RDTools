"""Delivery webhook event ledger model (P12).

Persists verified external deliveries (GitHub, GitLab, CI) and deduplicates
them based on (integration_id, delivery_id) unique constraint.
"""

from __future__ import annotations

import uuid
from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import TimezoneAwareModelMixin
from app.models.integration import Integration


class DeliveryWebhookEvent(TimezoneAwareModelMixin, Base):
    __tablename__ = "delivery_webhook_events"
    __table_args__ = (
        UniqueConstraint("integration_id", "delivery_id", name="uq_delivery_webhook_events_id"),
    )

    integration_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="processed")
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    integration: Mapped["Integration"] = relationship(lazy="selectin")
