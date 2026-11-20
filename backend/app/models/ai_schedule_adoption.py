"""Durable receipt for one applied AI schedule suggestion (F5).

Applying a suggestion used to write its receipt into ``draft_adoptions``
(whose foreign key points at test-case drafts). The receipt now lives here:
one row per ``(suggestion_id, operation_id)``, so a replay can be answered
from durable state instead of a unique-constraint failure.
"""

from __future__ import annotations

import uuid

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class AIScheduleAdoption(BaseModelMixin, Base):
    """One applied schedule suggestion (the F5 apply receipt)."""

    __tablename__ = "ai_schedule_adoptions"
    __table_args__ = (
        UniqueConstraint(
            "suggestion_id",
            "operation_id",
            name="uq_ai_schedule_adoption_operation",
        ),
    )

    suggestion_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("ai_schedule_suggestions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    operation_id: Mapped[str] = mapped_column(String(100), nullable=False)
    # Normalized request digest: same operation_id + same hash replays, a
    # different hash for the same operation_id is a conflict.
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decided_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    created_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    updated_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # F4: the one quality feedback value per receipt (§4.4); NULL = no反馈 yet.
    quality_feedback: Mapped[dict | None] = mapped_column(JSON, nullable=True)
