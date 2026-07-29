"""Project model."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text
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
