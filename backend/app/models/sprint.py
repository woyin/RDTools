"""Sprint and SprintItem models."""

import enum
import uuid
from datetime import date

from sqlalchemy import Date, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import BaseModelMixin


class SprintStatus(str, enum.Enum):
    planning = "planning"
    active = "active"
    completed = "completed"
    cancelled = "cancelled"


class SprintItemType(str, enum.Enum):
    requirement = "requirement"
    task = "task"
    bug = "bug"


class SprintItemStatus(str, enum.Enum):
    todo = "todo"
    in_progress = "in_progress"
    in_review = "in_review"
    done = "done"


class Sprint(BaseModelMixin, Base):
    __tablename__ = "sprints"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[SprintStatus] = mapped_column(
        Enum(SprintStatus), default=SprintStatus.planning
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="sprints", lazy="selectin")  # noqa: F821
    items: Mapped[list["SprintItem"]] = relationship(
        back_populates="sprint", lazy="selectin", cascade="all, delete-orphan"
    )


class SprintItem(BaseModelMixin, Base):
    __tablename__ = "sprint_items"

    sprint_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sprints.id"), nullable=False
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("requirements.id"), nullable=True
    )
    item_type: Mapped[SprintItemType] = mapped_column(
        Enum(SprintItemType), default=SprintItemType.task
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[SprintItemStatus] = mapped_column(
        Enum(SprintItemStatus), default=SprintItemStatus.todo
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    story_points: Mapped[int | None] = mapped_column(Integer, nullable=True)

    sprint: Mapped["Sprint"] = relationship(back_populates="items", lazy="selectin")
    assignee: Mapped["User | None"] = relationship(lazy="selectin")  # noqa: F821
