"""Project model."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.portfolio import Portfolio
    from app.models.sprint import Sprint
    from app.models.team import ProjectTeam
    from app.models.user import User
    from app.models.milestone import Milestone
    from app.models.work_item import WorkItem


class ProjectStatus(str, enum.Enum):
    planning = "planning"
    active = "active"
    archived = "archived"
    completed = "completed"


class Project(BaseModelMixin, Base):
    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    key: Mapped[str] = mapped_column(
        String(20), unique=True, index=True, nullable=False
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=ProjectStatus.active.value
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("portfolios.id"), nullable=True, index=True
    )
    # JR-M01: next work item number to hand out; incremented atomically via
    # UPDATE ... RETURNING so concurrent creations never collide (no gaps on
    # rollback because the counter bump rolls back with the insert).
    next_work_item_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    event_sequence: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    # Monday=0 through Sunday=6. Missing project configuration means the
    # conventional Monday-Friday work week.
    working_days: Mapped[list[int]] = mapped_column(
        JSON,
        default=lambda: [0, 1, 2, 3, 4],
        server_default="[0,1,2,3,4]",
        nullable=False,
    )
    # PM03: default behavior keeps status changes open while dependency risk
    # remains visible. Projects may opt into enforcing blockers centrally.
    block_on_dependencies: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # AI feature switches and monthly budget are project-owned settings. An
    # empty object preserves the legacy behavior (registered features enabled).
    ai_settings: Mapped[dict] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )

    owner: Mapped["User"] = relationship(
        back_populates="owned_projects", lazy="selectin"
    )
    portfolio: Mapped["Portfolio | None"] = relationship(
        back_populates="projects", lazy="selectin"
    )
    team_links: Mapped[list["ProjectTeam"]] = relationship(
        back_populates="project", lazy="select", cascade="all, delete-orphan"
    )
    work_items: Mapped[list["WorkItem"]] = relationship(
        back_populates="project", lazy="select"
    )
    sprints: Mapped[list["Sprint"]] = relationship(
        back_populates="project", lazy="select"
    )
    milestones: Mapped[list["Milestone"]] = relationship(
        back_populates="project", lazy="select", cascade="all, delete-orphan"
    )
