"""Decision receipts for the typed AI draft table."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class AIDraftAdoption(BaseModelMixin, Base):
    """Durable outcome of accepting or rejecting an ``AIDraft``."""

    __tablename__ = "ai_draft_adoptions"
    __table_args__ = (
        UniqueConstraint("draft_id", "operation_id", name="uq_ai_draft_operation"),
    )

    draft_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("ai_drafts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    operation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision: Mapped[bool] = mapped_column(Boolean, nullable=False)
    decided_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    created_case_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    # F4 (§4.4): the one quality feedback value per receipt. ``feedback``
    # above keeps its original meaning (a copy of the decision note).
    quality_feedback: Mapped[dict | None] = mapped_column(JSON, nullable=True)
