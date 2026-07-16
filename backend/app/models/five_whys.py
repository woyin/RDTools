"""Five Whys (五问法) models: root cause analysis sessions, why chains, corrective actions."""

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
    from app.models.user import User


class AnalysisStatus(str, enum.Enum):
    draft = "draft"
    in_progress = "in_progress"
    completed = "completed"
    verified = "verified"


class RootCauseCategory(str, enum.Enum):
    human = "human"               # 人为因素
    process = "process"           # 流程问题
    technology = "technology"     # 技术问题
    resource = "resource"         # 资源不足
    communication = "communication"  # 沟通问题
    environment = "environment"   # 环境问题
    other = "other"


class FiveWhysAnalysis(BaseModelMixin, Base):
    __tablename__ = "five_whys_analyses"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=AnalysisStatus.draft.value, index=True
    )
    # The problem statement
    problem_statement: Mapped[str] = mapped_column(Text, nullable=False)
    # Context: when/where did the problem occur
    occurrence_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Linked entity (e.g. a defect, incident, issue)
    linked_entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    linked_entity_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # AI-generated summary
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Final root cause
    root_cause_category: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )
    root_cause_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship(lazy="selectin")
    why_chain: Mapped[list["WhyStep"]] = relationship(
        back_populates="analysis", lazy="selectin", cascade="all, delete-orphan"
    )
    actions: Mapped[list["CorrectiveAction"]] = relationship(
        back_populates="analysis", lazy="selectin", cascade="all, delete-orphan"
    )
    participants: Mapped[list["AnalysisParticipant"]] = relationship(
        back_populates="analysis", lazy="select", cascade="all, delete-orphan"
    )


class WhyStep(BaseModelMixin, Base):
    __tablename__ = "why_steps"

    analysis_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("five_whys_analyses.id"), nullable=False, index=True
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False)  # 1-5 (or more)
    question: Mapped[str] = mapped_column(Text, nullable=False)   # "为什么会..."
    answer: Mapped[str] = mapped_column(Text, nullable=False)     # "因为..."
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)  # Supporting evidence
    is_root_cause: Mapped[bool] = mapped_column(default=False)
    ai_suggested: Mapped[bool] = mapped_column(default=False)

    analysis: Mapped["FiveWhysAnalysis"] = relationship(back_populates="why_chain", lazy="selectin")


class CorrectiveAction(BaseModelMixin, Base):
    __tablename__ = "corrective_actions"

    analysis_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("five_whys_analyses.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    due_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="pending")  # pending, in_progress, done, cancelled
    priority: Mapped[str] = mapped_column(String(50), default="medium")
    # Which why step does this address?
    target_why_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completed_at: Mapped[str | None] = mapped_column(String(30), nullable=True)

    analysis: Mapped["FiveWhysAnalysis"] = relationship(back_populates="actions", lazy="selectin")
    assignee: Mapped["User | None"] = relationship(lazy="selectin")


class AnalysisParticipant(BaseModelMixin, Base):
    __tablename__ = "analysis_participants"

    analysis_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("five_whys_analyses.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(50), default="participant")  # facilitator, participant, observer

    analysis: Mapped["FiveWhysAnalysis"] = relationship(back_populates="participants", lazy="raise")
