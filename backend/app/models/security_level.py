"""Issue Security Level — restrict visibility of work items to specific roles."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.work_item import WorkItem


class SecurityLevel(BaseModelMixin, Base):
    """A security level within a project (e.g. 'Internal Only', 'Management')."""

    __tablename__ = "security_levels"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_security_level_project_name"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Comma-separated roles that can see issues with this level
    allowed_roles: Mapped[str] = mapped_column(
        String(200), default="owner,admin", nullable=False
    )

    project: Mapped["Project"] = relationship(lazy="selectin")


class WorkItemSecurityLevel(BaseModelMixin, Base):
    """Link a work item to a security level (one-to-one)."""

    __tablename__ = "work_item_security_levels"
    __table_args__ = (
        UniqueConstraint("work_item_id", name="uq_wi_security_level"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    security_level_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("security_levels.id", ondelete="CASCADE"), nullable=False, index=True
    )

    work_item: Mapped["WorkItem"] = relationship(lazy="selectin")
    security_level: Mapped["SecurityLevel"] = relationship(lazy="selectin")
