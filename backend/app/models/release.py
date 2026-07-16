"""Release management models."""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Date, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem


class ReleaseStatus(str, enum.Enum):
    planning = "planning"
    in_progress = "in_progress"
    ready = "ready"
    released = "released"
    cancelled = "cancelled"


class ReleaseItemStatus(str, enum.Enum):
    planned = "planned"
    in_progress = "in_progress"
    verified = "verified"
    released = "released"
    blocked = "blocked"


class Release(BaseModelMixin, Base):
    __tablename__ = "releases"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default=ReleaseStatus.planning.value)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    release_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship(lazy="selectin")
    owner: Mapped["User | None"] = relationship(lazy="selectin")
    items: Mapped[list["ReleaseItem"]] = relationship(
        back_populates="release", lazy="select", cascade="all, delete-orphan"
    )


class ReleaseItem(BaseModelMixin, Base):
    __tablename__ = "release_items"

    release_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("releases.id"), nullable=False, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default=ReleaseItemStatus.planned.value)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk: Mapped[str | None] = mapped_column(Text, nullable=True)

    release: Mapped["Release"] = relationship(back_populates="items", lazy="selectin")
    work_item: Mapped["WorkItem | None"] = relationship(lazy="selectin")
    owner: Mapped["User | None"] = relationship(lazy="selectin")
