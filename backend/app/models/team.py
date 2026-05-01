"""Team/membership model."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.portfolio import Portfolio
    from app.models.project import Project
    from app.models.user import User


class MemberRole(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    member = "member"
    viewer = "viewer"


class TeamRole(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    member = "member"
    viewer = "viewer"


class TeamStatus(str, enum.Enum):
    active = "active"
    archived = "archived"


class Team(BaseModelMixin, Base):
    __tablename__ = "teams"

    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("portfolios.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default=TeamStatus.active.value)

    portfolio: Mapped["Portfolio | None"] = relationship(back_populates="teams", lazy="selectin")
    members: Mapped[list["TeamMember"]] = relationship(
        back_populates="team", lazy="selectin", cascade="all, delete-orphan"
    )
    project_links: Mapped[list["ProjectTeam"]] = relationship(
        back_populates="team", lazy="selectin", cascade="all, delete-orphan"
    )


class TeamMember(BaseModelMixin, Base):
    __tablename__ = "team_members"
    __table_args__ = (
        UniqueConstraint("team_id", "user_id", name="uq_team_member"),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(50), default=TeamRole.member.value)

    team: Mapped["Team"] = relationship(back_populates="members", lazy="selectin")
    user: Mapped["User"] = relationship(lazy="selectin")


class ProjectTeam(BaseModelMixin, Base):
    __tablename__ = "project_teams"
    __table_args__ = (
        UniqueConstraint("project_id", "team_id", name="uq_project_team"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(50), default=TeamRole.member.value)

    project: Mapped["Project"] = relationship(back_populates="team_links", lazy="selectin")
    team: Mapped["Team"] = relationship(back_populates="project_links", lazy="selectin")


class ProjectMember(BaseModelMixin, Base):
    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(
        String(50), default=MemberRole.member.value
    )

    project: Mapped["Project"] = relationship(lazy="selectin")
    user: Mapped["User"] = relationship(lazy="selectin")
