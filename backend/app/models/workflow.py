"""Configurable workflow transition model."""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class WorkflowEntityType(str, enum.Enum):
    requirement = "requirement"
    issue = "issue"
    work_item = "work_item"
    test_run = "test_run"
    release = "release"
    approval = "approval"


class WorkflowTransition(BaseModelMixin, Base):
    __tablename__ = "workflow_transitions"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "team_id",
            "entity_type",
            "from_status",
            "to_status",
            name="uq_workflow_transition",
        ),
    )

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    from_status: Mapped[str] = mapped_column(String(80), nullable=False)
    to_status: Mapped[str] = mapped_column(String(80), nullable=False)
    role_required: Mapped[str | None] = mapped_column(String(50), nullable=True)
    guard_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    automation_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Optional team ownership: when set, this transition belongs to a team's
    # workflow rather than a project-wide one. A team can customize its own
    # workflow without affecting other teams in the same project.
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=True, index=True
    )
    # Visualization hints for the workflow designer UI.
    node_color: Mapped[str | None] = mapped_column(String(20), nullable=True)
    node_position_x: Mapped[int | None] = mapped_column(Integer, nullable=True)
    node_position_y: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Whether the target status is a terminal (final) state in this workflow.
    is_terminal: Mapped[bool] = mapped_column(Boolean, default=False)
