"""Requirement model with tree hierarchy."""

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
    from app.models.project import Project
    from app.models.test_case import TestCase
    from app.models.user import User
    from app.models.work_item import WorkItem


class RequirementType(str, enum.Enum):
    business = "business"
    stakeholder = "stakeholder"
    functional = "functional"  # legacy alias for solution_functional
    non_functional = "non_functional"  # legacy alias for solution_non_functional
    solution_functional = "solution_functional"
    solution_non_functional = "solution_non_functional"
    transition = "transition"
    constraint = "constraint"


class RequirementPriority(str, enum.Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class RequirementStatus(str, enum.Enum):
    draft = "draft"
    under_review = "under_review"
    approved = "approved"
    in_progress = "in_progress"
    implemented = "implemented"
    verified = "verified"
    rejected = "rejected"


class Requirement(BaseModelMixin, Base):
    __tablename__ = "requirements"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("requirements.id"), nullable=True, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[str] = mapped_column(
        String(50), default=RequirementType.functional.value
    )
    priority: Mapped[str] = mapped_column(
        String(50), default=RequirementPriority.medium.value
    )
    status: Mapped[str] = mapped_column(
        String(50), default=RequirementStatus.draft.value, index=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    reporter_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    business_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_outcome: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    value_metric: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stakeholder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    project: Mapped["Project"] = relationship(
        back_populates="requirements", lazy="selectin"
    )
    parent: Mapped["Requirement | None"] = relationship(
        back_populates="children", remote_side="Requirement.id", lazy="selectin"
    )
    children: Mapped[list["Requirement"]] = relationship(
        back_populates="parent", lazy="select"
    )
    assignee: Mapped["User | None"] = relationship(
        foreign_keys=[assignee_id], lazy="selectin"
    )
    reporter: Mapped["User"] = relationship(
        foreign_keys=[reporter_id], lazy="selectin"
    )
    work_item: Mapped["WorkItem | None"] = relationship(lazy="selectin")
    test_cases: Mapped[list["TestCase"]] = relationship(
        back_populates="requirement", lazy="select"
    )
