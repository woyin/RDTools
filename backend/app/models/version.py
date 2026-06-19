"""Version model — project versions for Affects/Fix version tracking."""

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


class VersionStatus(str, enum.Enum):
    unreleased = "unreleased"
    released = "released"
    archived = "archived"


class ProjectVersion(BaseModelMixin, Base):
    """A project version (e.g. v1.0, v2.0-beta)."""

    __tablename__ = "project_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_version_project_name"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default=VersionStatus.unreleased.value, index=True
    )
    released_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True
    )

    project: Mapped["Project"] = relationship(lazy="selectin")
    releaser: Mapped["User | None"] = relationship(lazy="selectin")


class WorkItemVersion(BaseModelMixin, Base):
    """Many-to-many link between WorkItem and ProjectVersion."""

    __tablename__ = "work_item_versions"
    __table_args__ = (
        UniqueConstraint("work_item_id", "version_id", "version_type", name="uq_wi_version"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("project_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # "affects" or "fix"
    version_type: Mapped[str] = mapped_column(String(20), nullable=False)

    work_item: Mapped["WorkItem"] = relationship(lazy="selectin")
    version: Mapped["ProjectVersion"] = relationship(lazy="selectin")
