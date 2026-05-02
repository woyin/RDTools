"""Automation rule and execution log models."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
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


class AutomationAction(str, enum.Enum):
    create_issue = "create_issue"
    create_approval = "create_approval"
    notify_owner = "notify_owner"
    generate_ai_summary = "generate_ai_summary"
    update_status = "update_status"


class AutomationRunStatus(str, enum.Enum):
    pending = "pending"
    success = "success"
    failed = "failed"
    skipped = "skipped"


class AutomationRule(BaseModelMixin, Base):
    __tablename__ = "automation_rules"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_automation_rule_project_name"),
        CheckConstraint(
            "trigger in ('status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual')",
            name="ck_automation_rule_trigger",
        ),
        CheckConstraint(
            "action in ('create_issue', 'create_approval', 'notify_owner', 'generate_ai_summary', 'update_status')",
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
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    runs: Mapped[list["AutomationRun"]] = relationship(
        back_populates="rule", lazy="selectin", cascade="all, delete-orphan"
    )


class AutomationRun(BaseModelMixin, Base):
    __tablename__ = "automation_runs"
    __table_args__ = (
        CheckConstraint(
            "status in ('pending', 'success', 'failed', 'skipped')",
            name="ck_automation_run_status",
        ),
        Index("ix_automation_runs_rule_executed", "rule_id", "executed_at"),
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

    rule: Mapped["AutomationRule"] = relationship(back_populates="runs", lazy="selectin")
