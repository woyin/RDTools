"""Lean Kanban models: board configuration, columns, WIP limits, swimlanes."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.actor import ActorType
from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project


class BoardType(str, enum.Enum):
    team = "team"
    project = "project"
    personal = "personal"


class KanbanBoard(BaseModelMixin, Base):
    __tablename__ = "kanban_boards"

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    board_type: Mapped[str] = mapped_column(
        String(50), default=BoardType.project.value
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    # Lean metrics config
    show_cycle_time: Mapped[bool] = mapped_column(default=True)
    show_lead_time: Mapped[bool] = mapped_column(default=True)
    show_throughput: Mapped[bool] = mapped_column(default=True)
    show_cfd: Mapped[bool] = mapped_column(default=True)  # Cumulative Flow Diagram

    project: Mapped["Project | None"] = relationship(lazy="selectin")
    columns: Mapped[list["KanbanColumn"]] = relationship(
        back_populates="board", lazy="selectin", cascade="all, delete-orphan"
    )
    swimlanes: Mapped[list["KanbanSwimlane"]] = relationship(
        back_populates="board", lazy="selectin", cascade="all, delete-orphan"
    )


class KanbanColumn(BaseModelMixin, Base):
    __tablename__ = "kanban_columns"

    board_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("kanban_boards.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status_key: Mapped[str] = mapped_column(String(50), nullable=False)  # maps to work item status
    # JR-W01: optional multi-status mapping; when set it overrides status_key
    # for WIP counting and card placement (status_key stays the canonical
    # single status for back-compat with existing readers).
    statuses: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    wip_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    color: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_done_column: Mapped[bool] = mapped_column(default=False)  # items here count as done
    is_blocked_column: Mapped[bool] = mapped_column(default=False)  # items here are blocked

    board: Mapped["KanbanBoard"] = relationship(back_populates="columns", lazy="selectin")


class KanbanSwimlane(BaseModelMixin, Base):
    __tablename__ = "kanban_swimlanes"

    board_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("kanban_boards.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    color: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    # Optional filter criteria
    filter_priority: Mapped[str | None] = mapped_column(String(50), nullable=True)
    filter_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    filter_assignee_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)

    board: Mapped["KanbanBoard"] = relationship(back_populates="swimlanes", lazy="selectin")


class KanbanCardMove(BaseModelMixin, Base):
    """Tracks card movement history for cycle time / CFD calculations."""
    __tablename__ = "kanban_card_moves"

    board_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("kanban_boards.id"), nullable=False, index=True
    )
    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True
    )
    from_column: Mapped[str | None] = mapped_column(String(50), nullable=True)
    to_column: Mapped[str] = mapped_column(String(50), nullable=False)
    moved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True
    )
    actor_type: Mapped[str] = mapped_column(
        String(20),
        default=ActorType.human.value,
        server_default=ActorType.human.value,
        nullable=False,
    )
