"""AI Usage and Cost Attribution Model (T10).

Persists attributable token consumption and financial cost for AI operations:
- Records exact call_id, task/operation type, subject references
- Tracks prompt_tokens, completion_tokens, cached_tokens, latency
- Records pricing version and calculated USD cost with exact numeric precision
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import TimezoneAwareModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User


class AIUsageRecord(TimezoneAwareModelMixin, Base):
    __tablename__ = "ai_usage_records"
    __table_args__ = (
        ForeignKeyConstraint(["job_id", "project_id"], ["execution_jobs.id", "execution_jobs.project_id"], name="fk_usage_job_project"),
        ForeignKeyConstraint(["attempt_id", "job_id"], ["execution_attempts.id", "execution_attempts.job_id"], name="fk_usage_attempt_job"),
        CheckConstraint("attempt_id IS NULL OR job_id IS NOT NULL", name="ck_usage_attempt_requires_job"),
    )

    call_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Attribution context
    task_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # intake, sdlc, schedule, test, agent
    feature_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    budget_reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey(
            "ai_budget_reservations.id", ondelete="SET NULL", name="fk_ai_usage_budget_reservation"
        ), nullable=True, index=True
    )
    subject_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    attempt_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    draft_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)

    # Model and provider details
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Token usage metrics
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Cost calculation
    pricing_version: Mapped[str] = mapped_column(String(50), nullable=False, default="2026-q1")
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    measurement_status: Mapped[str] = mapped_column(String(50), nullable=False, default="measured")
    allocation_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="allocated", server_default="allocated",
    )
    outcome_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="success", server_default="success",
    )
    provider_request_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    provider_details: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["Project | None"] = relationship(lazy="selectin")
    user: Mapped["User | None"] = relationship(lazy="selectin")
