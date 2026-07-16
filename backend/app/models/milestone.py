"""Project milestone model.

A milestone is a project-scoped checkpoint with a target date and a status.
Work items can reference a milestone to track delivery toward it. Milestones
give project managers a lightweight release/phase view without the full weight
of a Release or Sprint.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class MilestoneStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    completed = "completed"
    overdue = "overdue"


class Milestone(BaseModelMixin, Base):
    __tablename__ = "milestones"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=MilestoneStatus.open.value, index=True
    )
    due_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    project = relationship("Project", back_populates="milestones", lazy="selectin")
