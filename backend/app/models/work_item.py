"""Unified work item and intake source models."""

from __future__ import annotations

import enum
import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Date, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.label import Label
    from app.models.milestone import Milestone
    from app.models.portfolio import Portfolio
    from app.models.project import Project
    from app.models.team import Team
    from app.models.user import User


class WorkItemType(str, enum.Enum):
    requirement = "requirement"
    epic = "epic"
    story = "story"
    subtask = "subtask"
    bug = "bug"
    change = "change"
    task = "task"
    idea = "idea"
    decision_follow_up = "decision_follow_up"
    technical_debt = "technical_debt"


class WorkItemStatus(str, enum.Enum):
    needs_triage = "needs_triage"
    needs_review = "needs_review"
    ready_for_planning = "ready_for_planning"
    in_progress = "in_progress"
    needs_validation = "needs_validation"
    done = "done"
    closed = "closed"


class WorkItemPriority(str, enum.Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class WorkItemResolution(str, enum.Enum):
    """JR-M03: how an item was resolved once it reached a done-class status."""

    done = "done"
    wont_do = "wont_do"
    duplicate = "duplicate"
    cannot_reproduce = "cannot_reproduce"
    obsolete = "obsolete"


class IntakeSourceType(str, enum.Enum):
    manual = "manual"
    pasted_text = "pasted_text"
    meeting_note = "meeting_note"
    chat_excerpt = "chat_excerpt"
    git_reference = "git_reference"
    external_issue = "external_issue"
    customer_feedback = "customer_feedback"


class WorkItemLinkType(str, enum.Enum):
    blocks = "blocks"
    blocked_by = "blocked_by"
    duplicates = "duplicates"
    relates_to = "relates_to"


class WorkItem(BaseModelMixin, Base):
    __tablename__ = "work_items"
    # JR-M01: project-scoped sequential number; the composed key is
    # ``{project.key}-{number}``. Items without a project keep key = None.
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_work_item_project_number"),
        # JR-M04: fractional-index backlog ranks; COLLATE "C" on PostgreSQL
        # keeps index order bytewise so SQLite and PostgreSQL sort identically.
        # The unique constraint turns concurrent placements onto the same gap
        # into a clean conflict instead of silently duplicated ranks (NULL
        # ranks stay allowed — items without a project).
        Index("ix_work_items_project_rank", "project_id", "rank"),
        UniqueConstraint("project_id", "rank", name="uq_work_item_project_rank"),
        # JR-M06: external dedup key (CI check failures). Unique like the old
        # issues.source_key; multiple NULLs stay allowed.
        UniqueConstraint("source_key", name="uq_work_items_source_key"),
    )

    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("portfolios.id"), nullable=True, index=True
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=True, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("milestones.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # JR-M01: allocated atomically from projects.next_work_item_number.
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # JR-M04: fractional-index backlog rank (ASCII base62, ''-free; None =
    # unranked / no project). See app/work_items/ranking.py.
    rank: Mapped[str | None] = mapped_column(
        String(64).with_variant(String(64, collation="C"), "postgresql"), nullable=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[str] = mapped_column(String(50), default=WorkItemType.requirement.value, index=True)
    status: Mapped[str] = mapped_column(String(50), default=WorkItemStatus.needs_triage.value, index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    priority: Mapped[str] = mapped_column(String(50), default=WorkItemPriority.medium.value, index=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    reporter_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)  # JR-M03: deprecated, kept one version; use labels
    # JR-M03: planning fields.
    story_points: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(30), nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # JR-M05: defect fields merged from the legacy issues table.
    severity: Mapped[str | None] = mapped_column(String(50), nullable=True)
    environment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reproduction_steps: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    original_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    remaining_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    completion_percentage: Mapped[float] = mapped_column(Float, default=0.0)
    source_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # JR-M08: merged Requirement provenance. requirement_kind is the
    # normalized original requirement type (functional/non_functional legacy
    # aliases folded to solution_*); non-NULL marks this item as a
    # requirement-derived work item.
    requirement_kind: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    business_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_outcome: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    value_metric: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stakeholder: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # --- R05: executable task brief (all nullable; legacy rows stay valid) ---
    # Execution constraints / guardrails for an agent-driven run.
    execution_constraints: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The repository a coding run must target; SET NULL keeps the item when
    # the repository is deleted.
    target_repository_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("repositories.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # Structured acceptance checklist: [{"id": "...", "text": "..."}].
    # Empty/NULL = idea-stage item without executable acceptance yet.
    acceptance_items: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # PO clarification Q&A. Required unanswered entries block agent delegation.
    clarification_questions: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False
    )
    # JR-M06: external dedup key (e.g. CI check failures from the managed
    # delivery flow, formerly issues.source_key). NULL = human-created item.
    source_key: Mapped[str | None] = mapped_column(String(255), nullable=True)

    portfolio: Mapped["Portfolio | None"] = relationship(back_populates="work_items", lazy="selectin")
    team: Mapped["Team | None"] = relationship(lazy="selectin")
    project: Mapped["Project | None"] = relationship(back_populates="work_items", lazy="selectin")

    @property
    def key(self) -> str | None:
        """JR-M01 canonical key: ``{project.key}-{number}`` or None."""

        if self.number is None or self.project_id is None:
            return None
        project = self.project
        if project is None:
            return None
        return f"{project.key}-{self.number}"

    @property
    def canonical_key(self) -> str | None:
        """The key an alias resolution resolves to (same as :attr:`key`)."""

        return self.key
    parent: Mapped["WorkItem | None"] = relationship(
        back_populates="children", remote_side="WorkItem.id", lazy="selectin"
    )
    children: Mapped[list["WorkItem"]] = relationship(back_populates="parent", lazy="select")
    owner: Mapped["User | None"] = relationship(foreign_keys=[owner_id], lazy="selectin")
    reporter: Mapped["User | None"] = relationship(foreign_keys=[reporter_id], lazy="selectin")
    milestone: Mapped["Milestone | None"] = relationship(lazy="selectin")
    intake_sources: Mapped[list["IntakeSource"]] = relationship(
        back_populates="work_item", lazy="select", cascade="all, delete-orphan"
    )
    # JR-M03: project-scoped labels (replace-all writes via
    # app.work_items.labels.apply_labels).
    labels: Mapped[list["Label"]] = relationship(
        secondary="work_item_labels", lazy="selectin"
    )


class WorkItemKeyAlias(BaseModelMixin, Base):
    """JR-M01: keys a work item carried before a cross-project move.

    ``key`` is globally unique (project keys are unique, so composed keys
    never collide); resolution through :func:`app.work_items.keys.resolve`
    maps an old key back to the item's current identity.
    """

    __tablename__ = "work_item_key_aliases"

    key: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )


class IntakeSource(BaseModelMixin, Base):
    __tablename__ = "intake_sources"

    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    source_type: Mapped[str] = mapped_column(String(50), default=IntakeSourceType.manual.value, index=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    ai_suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)

    work_item: Mapped["WorkItem | None"] = relationship(back_populates="intake_sources", lazy="selectin")
    created_by: Mapped["User | None"] = relationship(lazy="selectin")


class WorkItemLink(BaseModelMixin, Base):
    __tablename__ = "work_item_links"

    source_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("work_items.id"), nullable=False, index=True)
    target_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("work_items.id"), nullable=False, index=True)
    link_type: Mapped[str] = mapped_column(String(50), default=WorkItemLinkType.relates_to.value)
