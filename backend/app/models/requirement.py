"""Requirement model with tree hierarchy."""

import enum
import uuid

from sqlalchemy import Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import BaseModelMixin


class RequirementType(str, enum.Enum):
    business = "business"
    stakeholder = "stakeholder"
    functional = "functional"
    non_functional = "non_functional"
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
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("requirements.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[RequirementType] = mapped_column(
        Enum(RequirementType), default=RequirementType.functional
    )
    priority: Mapped[RequirementPriority] = mapped_column(
        Enum(RequirementPriority), default=RequirementPriority.medium
    )
    status: Mapped[RequirementStatus] = mapped_column(
        Enum(RequirementStatus), default=RequirementStatus.draft
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    reporter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    project: Mapped["Project"] = relationship(back_populates="requirements", lazy="selectin")  # noqa: F821
    parent: Mapped["Requirement | None"] = relationship(
        back_populates="children", remote_side="Requirement.id", lazy="selectin"
    )
    children: Mapped[list["Requirement"]] = relationship(
        back_populates="parent", lazy="selectin"
    )
    assignee: Mapped["User | None"] = relationship(  # noqa: F821
        foreign_keys=[assignee_id], lazy="selectin"
    )
    reporter: Mapped["User"] = relationship(  # noqa: F821
        foreign_keys=[reporter_id], lazy="selectin"
    )
    test_cases: Mapped[list["TestCase"]] = relationship(  # noqa: F821
        back_populates="requirement", lazy="selectin"
    )
