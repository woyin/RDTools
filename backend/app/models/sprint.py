"""Sprint and SprintItem models.

JR-M09: sprint items are pure membership of work items — title,
description, story points, status and item type live on the work item.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date

from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, String, Text, UniqueConstraint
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


# JR-M09: SprintItemType/SprintItemStatus were removed with the standalone
# sprint item fields; board state now comes from the linked work item.
# Work-item statuses are bucketed for the sprint board as
# needs_triage/needs_review/ready_for_planning -> todo,
# in_progress -> in_progress, needs_validation -> in_review,
# done/closed -> done.
SPRINT_BOARD_BUCKETS = {
    "needs_triage": "todo",
    "needs_review": "todo",
    "ready_for_planning": "todo",
    "in_progress": "in_progress",
    "needs_validation": "in_review",
    "done": "done",
    "closed": "done",
}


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
    """Membership of one work item in one sprint (JR-M09).

    A work item sits in at most one planning/active sprint at a time
    (enforced by the service layer with a 409); completed-sprint history
    rows may coexist with a new active membership.
    """

    __tablename__ = "sprint_items"
    __table_args__ = (
        UniqueConstraint(
            "sprint_id", "work_item_id", name="uq_sprint_item_sprint_work_item"
        ),
    )

    sprint_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("sprints.id"), nullable=False, index=True
    )
    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=False, index=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    # T02: an independent human reviewer; agents may execute but never review.
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )

    sprint: Mapped["Sprint"] = relationship(back_populates="items", lazy="selectin")
    work_item: Mapped["WorkItem"] = relationship(lazy="selectin")
    assignee: Mapped["User | None"] = relationship(
        foreign_keys=[assignee_id], lazy="selectin"
    )
    reviewer: Mapped["User | None"] = relationship(
        foreign_keys=[reviewer_id], lazy="selectin"
    )
