"""Agent run persistence models.

Stores every agent execution (and its individual steps) so runs are
auditable, resumable, and visible in the frontend "AI Agent" panel.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class AgentRunStatus(str, enum.Enum):
    running = "running"
    completed = "completed"
    failed = "failed"
    awaiting_approval = "awaiting_approval"
    cancelled = "cancelled"


class AgentRun(BaseModelMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (UniqueConstraint("id", "project_id", name="uq_agent_run_id_project"),)

    execution_jobs = relationship("ExecutionJob", back_populates="agent_run", viewonly=True, lazy="raise")

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="legacy", server_default="legacy")
    context: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=AgentRunStatus.running.value, index=True
    )
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    # If the run is paused waiting for an approval, link it here.
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    step_count: Mapped[int] = mapped_column(Integer, default=0)
    # ADR-0002: persisted sandbox clone path so resume bypasses the
    # in-memory AIService._code_workspace_cache. Set when ApprovalRequired
    # is caught; cleared by the TTL sweeper after reclamation.
    workspace_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ADR-0002: structured failure code from AgentError classification
    # (sandbox_clone_failed / tool_timeout / provider_auth /
    # llm_unavailable / unknown). Null on non-failed runs.
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # --- R02: delivery lineage and execution identity (nullable for legacy) ---
    # The work item this run delivers against; SET NULL keeps run history
    # when the item is deleted.
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # Immutable input snapshot captured when this run is created. Retries
    # reuse this bundle even if the Work Item is edited later.
    context_bundle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("context_bundles.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # The repository the run operates on (when applicable).
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("repositories.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # Agent identity executing the run, when one is provisioned (T01);
    # distinct from user_id, which remains the human initiator.
    executor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Hash of the normalized input (goal + context + model) for reruns and
    # prompt-comparison analytics.
    input_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    authorization_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Retry lineage: 1-based attempt number and the run this one retries.
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    retry_of: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )

    steps = relationship(
        "AgentRunStep",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="AgentRunStep.index",
        lazy="selectin",
    )


class AgentRunStep(BaseModelMixin, Base):
    __tablename__ = "agent_run_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "operation_id", name="uq_agent_step_operation"),
        ForeignKeyConstraint(["attempt_id", "job_id"],
                             ["execution_attempts.id", "execution_attempts.job_id"],
                             name="fk_agent_step_attempt_job"),
        ForeignKeyConstraint(["effect_attempt_id", "job_id"],
                             ["execution_attempts.id", "execution_attempts.job_id"],
                             name="fk_agent_step_effect_attempt_job"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    thought: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool: Mapped[str | None] = mapped_column(String(100), nullable=True)
    arguments_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- R10: resumable checkpoints ---
    # read_only | idempotent_write | external_unsafe
    classification: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # intent_recorded (tool not yet executed) | completed | failed |
    # needs_verification (external outcome unknown — must not replay).
    step_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Stable logical operation across attempts; NULL means legacy/unproven.
    operation_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("execution_jobs.id"), nullable=True,
    )
    attempt_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # The attempt that committed the result may differ from the intent's attempt.
    effect_attempt_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # A successful DB effect and this receipt commit in the same transaction.
    effect_receipt: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    run = relationship("AgentRun", back_populates="steps")


class ContextBundle(BaseModelMixin, Base):
    """Persisted task-context snapshot (R07).

    One immutable snapshot of everything assembled for a run: source text,
    related wiki/requirement material, repository baseline, acceptance
    entries — each entry carrying a content digest and truncation notes.
    Snapshots are historical evidence: they are never updated, only created,
    so an old run keeps the exact inputs it was launched with. No secrets
    (credentials, tokens) are ever stored here.
    """

    __tablename__ = "context_bundles"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    # Normalized entries: [{kind, ref, version, sha256, text, truncated,
    # omitted_chars}]. Permission filtering happened before assembly.
    bundle: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Digest over the canonical normalized entries: identical inputs produce
    # identical input_hash, so two snapshots are comparable.
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # Character budget actually applied and the size of the omitted overflow.
    budget_chars: Mapped[int] = mapped_column(Integer, nullable=False)
    omitted_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Information the task needs but the project cannot provide yet.
    missing: Mapped[list | None] = mapped_column(JSON, nullable=True)


class ReviewRecord(BaseModelMixin, Base):
    """One independent review pass bound to a persisted snapshot (P04).

    review_status distinguishes "completed" (LLM answered, findings parsed)
    from "incomplete" (provider/parse/static failure — never a clean review)
    and "partial" (some snapshot content was not submitted to the reviewer).
    """

    __tablename__ = "review_records"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    snapshot_ref: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    review_status: Mapped[str] = mapped_column(String(20), nullable=False)
    covered_files: Mapped[list | None] = mapped_column(JSON, nullable=True)
    omitted_files: Mapped[list | None] = mapped_column(JSON, nullable=True)
    findings: Mapped[list | None] = mapped_column(JSON, nullable=True)
