"""Durable, ordered run events for replay (R14).

Persisted per-run event stream: monotonic seq (unique per run), attempt,
type, payload. Events commit in the SAME transaction as the state change
they describe, so an event is never visible before its state. Replay via
``after_seq`` pagination; duplicate consumption dedupes by seq.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class RunEvent(BaseModelMixin, Base):
    """One ordered event on a run's durable stream."""

    __tablename__ = "run_events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_run_event_seq"),
        # The (run_id, id) index supports after_seq keyset pagination.
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
