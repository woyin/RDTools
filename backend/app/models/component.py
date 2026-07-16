"""Component model — project-level functional modules with work item linkage."""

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
    from app.models.user import User
    from app.models.work_item import WorkItem


class Component(BaseModelMixin, Base):
    """A component within a project (e.g. 'Auth Module', 'API Gateway')."""

    __tablename__ = "components"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_component_project_name"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )

    project: Mapped["Project"] = relationship(lazy="selectin")
    lead: Mapped["User | None"] = relationship(lazy="selectin")


class WorkItemComponent(BaseModelMixin, Base):
    """Many-to-many link between WorkItem and Component."""

    __tablename__ = "work_item_components"
    __table_args__ = (
        UniqueConstraint("work_item_id", "component_id", name="uq_wi_component"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    component_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("components.id", ondelete="CASCADE"), nullable=False, index=True
    )

    work_item: Mapped["WorkItem"] = relationship(lazy="selectin")
    component: Mapped["Component"] = relationship(lazy="selectin")
