"""Human-supplied acceptance evidence for one Work Item (F3).

Append-only rows per kind (pull request / commit / test result / human
conclusion). ``work_item_revision`` records the item revision the evidence
was filed against, so an older revision can be marked stale; ``fingerprint``
makes a repeated save idempotent. Nothing here reads or writes executable
specs, and nothing here is written by automation.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class WorkItemAcceptanceEvidence(BaseModelMixin, Base):
    """One piece of human acceptance evidence (design §4.3)."""

    __tablename__ = "work_item_acceptance_evidence"
    __table_args__ = (
        UniqueConstraint(
            "work_item_id",
            "fingerprint",
            name="uq_work_item_evidence_fingerprint",
        ),
    )

    # Derived from the work item, never taken from the client.
    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("work_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    test_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    test_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    verdict: Mapped[str | None] = mapped_column(String(10), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # SHA-256 of the normalized payload; unique per work item (idempotent save).
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    work_item_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
