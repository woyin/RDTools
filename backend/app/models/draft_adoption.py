"""Adoption receipt for AI drafts: one durable record per decided action."""

from __future__ import annotations

import uuid

from sqlalchemy import JSON, Boolean, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class DraftAdoption(BaseModelMixin, Base):
    """Receipt of one adopt/reject decision on a draft.

    A client-supplied stable ``operation_id`` makes the decision idempotent:
    the unique constraint on (draft_id, operation_id) means replaying the
    same operation returns the original receipt instead of re-deciding, and
    a different request reusing the key is rejected. Legacy decisions made
    before receipts existed simply have no row; decisions without an
    operation id keep ``operation_id`` NULL (NULLs never collide).
    """

    __tablename__ = "draft_adoptions"
    __table_args__ = (
        UniqueConstraint("draft_id", "operation_id", name="uq_draft_operation"),
    )

    draft_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("test_case_drafts.id"),
        nullable=False,
        index=True,
    )
    # Client stable operation identifier (idempotency key); NULL for
    # decisions made without one.
    operation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # SHA-256 of the canonical request content for this decision.
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # True = adopted, False = rejected with feedback.
    decision: Mapped[bool] = mapped_column(Boolean, nullable=False)
    decided_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    # Formal records created by this decision (adopt path).
    created_case_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Rejection feedback, kept with the receipt for traceability.
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
