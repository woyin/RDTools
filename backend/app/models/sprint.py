"""Sprint and SprintItem models."""

from __future__ import annotations

import enum
import uuid
from datetime import date

from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem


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
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=SprintStatus.planning.value, index=True
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="sprints", lazy="selectin")
    items: Mapped[list["SprintItem"]] = relationship(
        back_populates="sprint", lazy="select", cascade="all, delete-orphan"
    )


class SprintItem(BaseModelMixin, Base):
    __tablename__ = "sprint_items"

    sprint_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("sprints.id"), nullable=False, index=True
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("requirements.id"), nullable=True, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    item_type: Mapped[str] = mapped_column(
        String(50), default=SprintItemType.task.value
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=SprintItemStatus.todo.value
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    # T02: an independent human reviewer; agents may execute but never review.
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    story_points: Mapped[int | None] = mapped_column(Integer, nullable=True)

    sprint: Mapped["Sprint"] = relationship(back_populates="items", lazy="selectin")
    work_item: Mapped["WorkItem | None"] = relationship(lazy="selectin")
    assignee: Mapped["User | None"] = relationship(
        foreign_keys=[assignee_id], lazy="selectin"
    )
    reviewer: Mapped["User | None"] = relationship(
        foreign_keys=[reviewer_id], lazy="selectin"
    )
