"""Gantt Chart models: tasks with timeline, dependencies, milestones."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import Date, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User


class GanttTaskStatus(str, enum.Enum):
    not_started = "not_started"
    in_progress = "in_progress"
    completed = "completed"
    on_hold = "on_hold"
    cancelled = "cancelled"


class GanttTaskType(str, enum.Enum):
    task = "task"
    milestone = "milestone"
    summary = "summary"


class DependencyType(str, enum.Enum):
    finish_to_start = "finish_to_start"  # FS
    start_to_start = "start_to_start"    # SS
    finish_to_finish = "finish_to_finish"  # FF
    start_to_finish = "start_to_finish"  # SF


class GanttTask(BaseModelMixin, Base):
    __tablename__ = "gantt_tasks"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("gantt_tasks.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    task_type: Mapped[str] = mapped_column(
        String(50), default=GanttTaskType.task.value
    )
    status: Mapped[str] = mapped_column(
        String(50), default=GanttTaskStatus.not_started.value, index=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    start_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    end_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0.0 ~ 1.0
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    color: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Linked entity (optional — can link a gantt task to a work item, requirement, sprint item)
    linked_entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    linked_entity_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)

    project: Mapped["Project"] = relationship(lazy="selectin")
    assignee: Mapped["User | None"] = relationship(lazy="selectin")
    # Dependencies where this task is the predecessor
    outgoing_deps: Mapped[list["GanttDependency"]] = relationship(
        back_populates="predecessor",
        lazy="select",
        foreign_keys="GanttDependency.predecessor_id",
        cascade="all, delete-orphan",
    )
    # Dependencies where this task is the successor
    incoming_deps: Mapped[list["GanttDependency"]] = relationship(
        back_populates="successor",
        lazy="select",
        foreign_keys="GanttDependency.successor_id",
        cascade="all, delete-orphan",
    )


class GanttDependency(BaseModelMixin, Base):
    __tablename__ = "gantt_dependencies"

    predecessor_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("gantt_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    successor_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("gantt_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dep_type: Mapped[str] = mapped_column(
        String(30), default=DependencyType.finish_to_start.value
    )
    lag_days: Mapped[int] = mapped_column(Integer, default=0)

    predecessor: Mapped["GanttTask"] = relationship(
        back_populates="outgoing_deps",
        lazy="selectin",
        foreign_keys=[predecessor_id],
    )
    successor: Mapped["GanttTask"] = relationship(
        back_populates="incoming_deps",
        lazy="selectin",
        foreign_keys=[successor_id],
    )
