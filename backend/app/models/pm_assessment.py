"""Project Manager Assessment models.

Defines the data structures for automated PM performance evaluation:
* AssessmentTemplate — reusable scoring template with weighted dimensions
* AssessmentDimension — individual scoring dimension (e.g. delivery, quality)
* AssessmentRecord — a concrete assessment run for a PM on a project
* DimensionScore — the score breakdown per dimension for a record
"""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String, Text, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.project import Project


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class AssessmentStatus(str, enum.Enum):
    draft = "draft"
    in_progress = "in_progress"
    completed = "completed"
    cancelled = "cancelled"


class DimensionCategory(str, enum.Enum):
    delivery = "delivery"           # 交付能力
    quality = "quality"             # 质量管控
    process = "process"             # 流程规范
    team = "team"                   # 团队管理
    innovation = "innovation"       # 创新改进
    risk_control = "risk_control"  # 风险管控


# ---------------------------------------------------------------------------
# Assessment Template (reusable scoring framework)
# ---------------------------------------------------------------------------

class AssessmentTemplate(BaseModelMixin, Base):
    __tablename__ = "assessment_templates"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    period_type: Mapped[str] = mapped_column(
        String(50), default="monthly"
    )  # monthly, quarterly, yearly

    dimensions: Mapped[list["AssessmentDimension"]] = relationship(
        back_populates="template",
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    records: Mapped[list["AssessmentRecord"]] = relationship(
        back_populates="template", lazy="select"
    )


class AssessmentDimension(BaseModelMixin, Base):
    __tablename__ = "assessment_dimensions"

    template_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("assessment_templates.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(
        String(50), default=DimensionCategory.delivery.value
    )
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_score_rule: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )  # e.g. "dora_deployment_frequency", "velocity_trend", "defect_density"
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    template: Mapped["AssessmentTemplate"] = relationship(
        back_populates="dimensions", lazy="selectin"
    )


# ---------------------------------------------------------------------------
# Assessment Record (a concrete evaluation)
# ---------------------------------------------------------------------------

class AssessmentRecord(BaseModelMixin, Base):
    __tablename__ = "assessment_records"

    template_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("assessment_templates.id"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    pm_user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(50), default=AssessmentStatus.draft.value, index=True
    )
    period_start: Mapped[str | None] = mapped_column(String(20), nullable=True)
    period_end: Mapped[str | None] = mapped_column(String(20), nullable=True)
    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_score: Mapped[float] = mapped_column(Float, default=100.0)
    level: Mapped[str | None] = mapped_column(String(50), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_scored_at: Mapped[str | None] = mapped_column(String(30), nullable=True)

    template: Mapped["AssessmentTemplate"] = relationship(
        back_populates="records", lazy="selectin"
    )
    project: Mapped["Project"] = relationship(lazy="selectin")
    pm_user: Mapped["User"] = relationship(lazy="selectin")
    dimension_scores: Mapped[list["DimensionScore"]] = relationship(
        back_populates="record",
        lazy="selectin",
        cascade="all, delete-orphan",
    )


class DimensionScore(BaseModelMixin, Base):
    __tablename__ = "dimension_scores"

    record_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("assessment_records.id"), nullable=False, index=True
    )
    dimension_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("assessment_dimensions.id"), nullable=False, index=True
    )
    score: Mapped[float] = mapped_column(Float, default=0.0)
    max_score: Mapped[float] = mapped_column(Float, default=100.0)
    auto_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    manual_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    record: Mapped["AssessmentRecord"] = relationship(
        back_populates="dimension_scores", lazy="selectin"
    )
    dimension: Mapped["AssessmentDimension"] = relationship(lazy="selectin")
