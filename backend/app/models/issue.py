"""Issue tracking model for Jira-like work management."""

from __future__ import annotations

import enum
import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class IssueType(str, enum.Enum):
    epic = "epic"
    story = "story"
    task = "task"
    bug = "bug"
    incident = "incident"
    improvement = "improvement"


class IssueStatus(str, enum.Enum):
    open = "open"
    triaged = "triaged"
    in_progress = "in_progress"
    in_review = "in_review"
    resolved = "resolved"
    closed = "closed"
    reopened = "reopened"


class IssuePriority(str, enum.Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class IssueSeverity(str, enum.Enum):
    blocker = "blocker"
    major = "major"
    minor = "minor"
    trivial = "trivial"


class Issue(BaseModelMixin, Base):
    __tablename__ = "issues"
    __table_args__ = (UniqueConstraint("source_key", name="uq_issues_source_key"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    issue_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    issue_type: Mapped[str] = mapped_column(String(50), default=IssueType.task.value)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default=IssueStatus.open.value, index=True)
    priority: Mapped[str] = mapped_column(String(50), default=IssuePriority.medium.value)
    severity: Mapped[str | None] = mapped_column(String(50), nullable=True)
    labels: Mapped[str | None] = mapped_column(Text, nullable=True)
    environment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reproduction_steps: Mapped[str | None] = mapped_column(Text, nullable=True)
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    story_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ai_triage: Mapped[str | None] = mapped_column(Text, nullable=True)

    # JR-M08: legacy requirement reference kept as a plain column (no FK —
    # the requirements table is dropped); JR-M05 converts these into
    # ``relates_to`` links via legacy_id_map.
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True
    )
    sprint_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("sprints.id"), nullable=True, index=True
    )
    test_case_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("test_cases.id"), nullable=True, index=True
    )
    release_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("releases.id"), nullable=True, index=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    reporter_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    related_work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("work_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_key: Mapped[str | None] = mapped_column(String(255), nullable=True)

    assignee = relationship("User", foreign_keys=[assignee_id], lazy="selectin")
    reporter = relationship("User", foreign_keys=[reporter_id], lazy="selectin")
