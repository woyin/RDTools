"""Project model."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.portfolio import Portfolio
    from app.models.requirement import Requirement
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
    requirements: Mapped[list["Requirement"]] = relationship(
        back_populates="project", lazy="select"
    )
    sprints: Mapped[list["Sprint"]] = relationship(
        back_populates="project", lazy="select"
    )
    milestones: Mapped[list["Milestone"]] = relationship(
        back_populates="project", lazy="select", cascade="all, delete-orphan"
    )
