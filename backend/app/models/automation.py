"""Automation rule and execution log models."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class AutomationTrigger(str, enum.Enum):
    status_changed = "status_changed"
    test_failed = "test_failed"
    approval_decided = "approval_decided"
    release_ready = "release_ready"
    manual = "manual"
    work_item_created = "work_item_created"
    work_item_updated = "work_item_updated"
    weekly_schedule = "weekly_schedule"


class AutomationAction(str, enum.Enum):
    create_issue = "create_issue"
    create_approval = "create_approval"
    notify_owner = "notify_owner"
    generate_ai_summary = "generate_ai_summary"
    update_status = "update_status"
    generate_ai_draft = "generate_ai_draft"


class AutomationRunStatus(str, enum.Enum):
    pending = "pending"
    running = "running"
    success = "success"
    failed = "failed"
    skipped = "skipped"
    cancelled = "cancelled"


class AutomationRule(BaseModelMixin, Base):
    __tablename__ = "automation_rules"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_automation_rule_project_name"),
        CheckConstraint(
            "trigger in ('status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual', 'work_item_created', 'work_item_updated', 'weekly_schedule')",
            name="ck_automation_rule_trigger",
        ),
        CheckConstraint(
            "action in ('create_issue', 'create_approval', 'notify_owner', 'generate_ai_summary', 'update_status', 'generate_ai_draft')",
            name="ck_automation_rule_action",
        ),
        Index("ix_automation_rules_project_trigger", "project_id", "trigger"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    trigger: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    condition: Mapped[str | None] = mapped_column(Text, nullable=True)
    action_config: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    runs: Mapped[list["AutomationRun"]] = relationship(
        back_populates="rule", lazy="select", cascade="all, delete-orphan"
    )


class AutomationRun(BaseModelMixin, Base):
    __tablename__ = "automation_runs"
    __table_args__ = (
        CheckConstraint(
            "status in ('pending', 'running', 'success', 'failed', 'skipped', 'cancelled')",
            name="ck_automation_run_status",
        ),
        Index("ix_automation_runs_rule_executed", "rule_id", "executed_at"),
        UniqueConstraint("idempotency_key", name="uq_automation_run_idempotency_key"),
    )

    rule_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("automation_rules.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(50), default=AutomationRunStatus.pending.value
    )
    event_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("execution_jobs.id", ondelete="SET NULL"), nullable=True
    )
    draft_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("ai_drafts.id", ondelete="SET NULL"), nullable=True
    )
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    rule: Mapped["AutomationRule"] = relationship(back_populates="runs", lazy="selectin")
