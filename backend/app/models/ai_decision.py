"""AI decision ledger — append-only record of human decisions on AI outputs."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID


class AIDecisionType(str, enum.Enum):
    accepted = "accepted"
    rejected = "rejected"
    modified = "modified"


class AIDecisionEvent(Base):
    """Append-only adoption ledger (no updated_at, mirrors AuditLog).

    Per-table ``accepted`` flags stay operational state; this ledger is the
    cross-type aggregation source for retro metrics and prompt tuning.
    """

    __tablename__ = "ai_decision_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    subject_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    # Immutable generation context copied from the draft when it is decided.
    # A persisted draft is the smallest current generation batch.
    generation_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True
    )
    task_type: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False, index=True
    )
