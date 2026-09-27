"""Project learned constraints (K01, R25).

Human rejection feedback becomes durable project memory: when a reviewer
rejects an agent's delivery with guidance, the reason is captured as a
structured constraint. AIContextManager injects active constraints into
subsequent agent prompts so the same mistake is not repeated.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import TimezoneAwareModelMixin


class ConstraintCategory(str, enum.Enum):
    architecture = "architecture"
    code_style = "code_style"
    security = "security"
    performance = "performance"


class ConstraintStatus(str, enum.Enum):
    active = "active"
    archived = "archived"


class LearnedConstraint(TimezoneAwareModelMixin, Base):
    """One durable project rule distilled from human rejection feedback."""

    __tablename__ = "project_learned_constraints"
    __table_args__ = (
        Index("ix_learned_constraints_project_status", "project_id", "status"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(
        String(50), nullable=False, default=ConstraintCategory.code_style.value
    )
    constraint_text: Mapped[str] = mapped_column(Text, nullable=False)
    anti_pattern_example: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ConstraintStatus.active.value
    )
