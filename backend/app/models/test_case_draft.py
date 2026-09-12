"""Test case draft model: persisted AI Draft awaiting human adoption."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.requirement import Requirement
    from app.models.user import User
    from app.models.work_item import WorkItem

#: Marker for metadata that predates versioned drafts and cannot be
#: recovered from stored rows.
UNKNOWN_GENERATION_META = "unknown"


class TestCaseDraft(BaseModelMixin, Base):
    __tablename__ = "test_case_drafts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("requirements.id"), nullable=True, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    suggested_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    test_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # AI Draft payload: {"test_cases": [...]}; adopting it is the only way it
    # becomes formal TestCase records. Entries created after D02 carry a
    # stable per-entry "item_id"; legacy entries fall back to index-based ids.
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    accepted: Mapped[bool | None] = mapped_column(Boolean, default=None)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- D02: versioning and generation provenance (nullable for legacy) ---
    # Draft content version, bumped by persisted edits (D04).
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Immutable copy of the first generation's payload; NULL means legacy row.
    original_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Source record version when the draft was generated; NULL = unknown.
    source_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Hash of the source text sent to the model; NULL = unknown.
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # How the draft was produced (provider/mode); NULL = unknown legacy row.
    generation_mode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str] = mapped_column(
        String(50), nullable=False, default=UNKNOWN_GENERATION_META
    )

    project: Mapped["Project"] = relationship(lazy="selectin")
    requirement: Mapped["Requirement | None"] = relationship(lazy="selectin")
    work_item: Mapped["WorkItem | None"] = relationship(lazy="selectin")
    suggester: Mapped["User"] = relationship(lazy="selectin")

    def item_id_for(self, item: dict, index: int) -> str:
        """Stable identity of a draft entry across reads and edits."""
        if isinstance(item, dict) and item.get("item_id"):
            return str(item["item_id"])
        return f"legacy-{index}"
