"""Project-scoped labels for Work Items (JR-M03).

A label belongs to exactly one project; uniqueness is enforced
case-insensitively inside the project via a stored ``name_lower`` column
(portable across SQLite and PostgreSQL, unlike functional unique indexes
through Alembic batch mode). Display keeps the original casing of the name
that created the label.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class Label(BaseModelMixin, Base):
    """A reusable, project-scoped work item label."""

    __tablename__ = "labels"
    __table_args__ = (
        UniqueConstraint("project_id", "name_lower", name="uq_labels_project_name_lower"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    name_lower: Mapped[str] = mapped_column(String(100), nullable=False)


class WorkItemLabel(Base):
    """Association between work items and labels."""

    __tablename__ = "work_item_labels"

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), primary_key=True
    )
    label_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("labels.id", ondelete="CASCADE"), primary_key=True
    )
