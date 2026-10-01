"""Generic typed AI Draft model (D08).

A second-generation draft record supporting Intake/排期/SDLC draft kinds
beyond test-case drafts. Payload shape is owned by the draft kind's
validator; adoption flows through the shared transactional adoption base
(``app/ai/drafts/adoption``) while each kind creates its own formal records.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import JSON, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class AIDraftKind(str, enum.Enum):
    """Draft kinds allowed to persist through the generic record."""

    intake = "intake"
    schedule = "schedule"
    sdlc = "sdlc"
    test_summary = "test_summary"
    defect_analysis = "defect_analysis"
    requirement_refinement = "requirement_refinement"
    work_item_decomposition = "work_item_decomposition"
    work_item_triage = "work_item_triage"
    project_report = "project_report"


class AIDraftStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    rejected = "rejected"


class AIDraft(BaseModelMixin, Base):
    __tablename__ = "ai_drafts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )

    # Payload schema version + kind-owned payload. Strictly validated on
    # write by the kind's validator; malformed payloads never persist.
    payload_schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    # Optimistic concurrency for edits/decisions (same semantics as
    # TestCaseDraft.revision).
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # Source references (e.g. the requirement/work item that seeded the
    # draft). Store only ids within the draft's own project.
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    # Generation provenance (same conventions as TestCaseDraft).
    source_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generation_mode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str] = mapped_column(
        String(50), nullable=False, default="unknown"
    )

    # Decision state: exactly one decision closes the draft (CAS-guarded).
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AIDraftStatus.pending.value, index=True
    )
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
