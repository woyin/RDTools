"""Persistence models for external coding-agent (ACP) sessions.

A CodingAgentRun tracks one long-lived invocation of an external coding agent
(Claude Code / Codex CLI / etc.) over the Agent Client Protocol against a
project repository (cloned GitHub repo or a configured local directory).
CodingAgentRunEvent stores the streamed agent events for auditability.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class CodingAgentRunStatus(str, enum.Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"
    timed_out = "timed_out"


class CodingAgentRun(BaseModelMixin, Base):
    __tablename__ = "coding_agent_runs"
    __table_args__ = (
        UniqueConstraint("id", "project_id", name="uq_coding_run_id_project"),
        Index("ix_coding_agent_runs_project_created", "project_id", "created_at"),
        Index("ix_coding_agent_runs_user_created", "user_id", "created_at"),
    )

    execution_jobs = relationship("ExecutionJob", back_populates="coding_run", viewonly=True, lazy="raise")

    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    user_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Frozen brief and authorization envelope shared by every execution
    # attempt for this coding run.
    context_bundle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("context_bundles.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    input_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    authorization_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # The agent run that delegated this coding execution (lineage root for
    # ADR-0001 Branch F); SET NULL preserves the coding run when the parent
    # agent run is deleted.
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    agent_name: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    workspace_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    base_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=CodingAgentRunStatus.pending.value, index=True
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    diff: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_files: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    events = relationship(
        "CodingAgentRunEvent",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="CodingAgentRunEvent.seq",
        lazy="selectin",
    )


class CodingAgentRunEvent(BaseModelMixin, Base):
    __tablename__ = "coding_agent_run_events"

    run_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("coding_agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)

    run = relationship("CodingAgentRun", back_populates="events")
