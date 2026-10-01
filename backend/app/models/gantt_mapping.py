"""Compatibility references from legacy Gantt rows to canonical plans."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class GanttTaskMapping(BaseModelMixin, Base):
    __tablename__ = "gantt_task_mappings"
    __table_args__ = (
        UniqueConstraint("legacy_task_id", name="uq_gantt_task_mapping_legacy"),
        Index("ix_gantt_task_mappings_project_status", "project_id", "mapping_status"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    legacy_task_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("gantt_tasks.id", ondelete="RESTRICT"), nullable=False
    )
    target_entity_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    target_entity_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    mapping_status: Mapped[str] = mapped_column(String(30), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class GanttDependencyMapping(BaseModelMixin, Base):
    __tablename__ = "gantt_dependency_mappings"
    __table_args__ = (
        UniqueConstraint("legacy_dependency_id", name="uq_gantt_dependency_mapping_legacy"),
        Index("ix_gantt_dependency_mappings_project_status", "project_id", "mapping_status"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    legacy_dependency_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("gantt_dependencies.id", ondelete="RESTRICT"), nullable=False
    )
    work_item_link_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_item_links.id", ondelete="SET NULL"), nullable=True
    )
    mapping_status: Mapped[str] = mapped_column(String(30), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
