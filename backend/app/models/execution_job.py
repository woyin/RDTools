"""Persistent execution jobs and attempts (R08).

Durable task model that decouples "an execution was requested" from "a
process is running it". Business logic only writes job INTENT rows; a
worker (R09) claims due jobs via database leases. Old agent runs are NOT
migrated into jobs — the two systems coexist until a later switch.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class ExecutionJobStatus(str, enum.Enum):
    pending = "pending"
    leased = "leased"
    running = "running"
    awaiting_approval = "awaiting_approval"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class ExecutionJobAction(str, enum.Enum):
    agent_run = "agent_run"
    coding_run = "coding_run"
    draft_summarize = "draft_summarize"
    scheduled_task = "scheduled_task"
    project_report_draft = "project_report_draft"


class ExecutionJob(BaseModelMixin, Base):
    """A durable execution intent with leasing metadata.

    The unique constraint on (action, idempotency_key) makes the same
    operation intent impossible to double-enqueue; NULL keys (legacy
    callers) never collide.
    """

    __tablename__ = "execution_jobs"
    __table_args__ = (
        UniqueConstraint("action", "idempotency_key", name="uq_execution_job_intent"),
        UniqueConstraint("id", "project_id", name="uq_execution_job_id_project"),
        CheckConstraint("agent_run_id IS NULL OR coding_run_id IS NULL", name="ck_job_one_run_type"),
        CheckConstraint(
            "(lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) "
            "OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL) "
            "OR (lineage_status = 'system' AND action IN ('scheduled_task', 'project_report_draft') "
            "AND agent_run_id IS NULL AND coding_run_id IS NULL)",
            name="ck_job_lineage_status",
        ),
        CheckConstraint(
            "(agent_run_id IS NULL OR action = 'agent_run') "
            "AND (coding_run_id IS NULL OR action = 'coding_run')",
            name="ck_job_run_action",
        ),
        ForeignKeyConstraint(["agent_run_id", "project_id"], ["agent_runs.id", "agent_runs.project_id"], name="fk_job_agent_run_project"),
        ForeignKeyConstraint(["coding_run_id", "project_id"], ["coding_agent_runs.id", "coding_agent_runs.project_id"], name="fk_job_coding_run_project"),
        Index("ix_execution_jobs_status_available", "status", "available_at"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    coding_run_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    lineage_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="legacy_unresolved", server_default="legacy_unresolved"
    )
    agent_run = relationship("AgentRun", back_populates="execution_jobs", viewonly=True, lazy="raise")
    coding_run = relationship("CodingAgentRun", back_populates="execution_jobs", viewonly=True, lazy="raise")

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ExecutionJobStatus.pending.value, index=True
    )
    # When the job becomes claimable (scheduling / retry backoff).
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Lease: exactly one live worker may hold the token for a job.
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Cooperative cancellation: workers poll this flag between steps.
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Timestamp when cancellation was applied (pending path).
    finished_cancel: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Structured failure information (never a bare traceback blob).
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    attempts = relationship(
        "ExecutionAttempt",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="ExecutionAttempt.attempt",
        lazy="selectin",
    )


class ExecutionAttempt(BaseModelMixin, Base):
    """One claim/execution attempt against a job (append-only history)."""

    __tablename__ = "execution_attempts"
    __table_args__ = (
        UniqueConstraint("job_id", "attempt", name="uq_execution_attempt"),
        UniqueConstraint("id", "job_id", name="uq_execution_attempt_id_job"),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("execution_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_token: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    workspace_path: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    job = relationship("ExecutionJob", back_populates="attempts")
