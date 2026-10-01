"""Version-bound AI summaries cached for project work items."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class AIWorkItemSummary(BaseModelMixin, Base):
    __tablename__ = "ai_work_item_summaries"
    __table_args__ = (
        UniqueConstraint(
            "work_item_id", "source_hash", "max_length",
            name="uq_ai_work_item_summary_source_length",
        ),
        Index("ix_ai_work_item_summaries_work_item_source", "work_item_id", "source_hash"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    max_length: Mapped[str] = mapped_column(String(20), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    key_points: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    generation_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(100), nullable=False)
