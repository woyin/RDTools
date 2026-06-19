"""Development process metrics models.

Stores efficiency metrics (cycle time, lead time, throughput, etc.) and
daily aggregated snapshots for trend analysis.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class WorkItemMetric(BaseModelMixin, Base):
    """Per-work-item efficiency metric (one row per measurement)."""

    __tablename__ = "work_item_metrics"

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    metric_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    # cycle_time, lead_time, wait_time, touch_time
    value_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # breakdown of phases (JSON): {"needs_triage": 3600, "in_progress": 7200, ...}
    phase_breakdown: Mapped[str | None] = mapped_column(Text, nullable=True)


class MetricDaily(Base):
    """Pre-aggregated daily metric snapshot for trend charts."""

    __tablename__ = "metrics_daily"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("teams.id"), nullable=True, index=True
    )
    metric_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    # cycle_time_p50, cycle_time_p95, throughput, wip_in_progress, defect_count, ...
    p50: Mapped[float | None] = mapped_column(Float, nullable=True)
    p75: Mapped[float | None] = mapped_column(Float, nullable=True)
    p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    p95: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg: Mapped[float | None] = mapped_column(Float, nullable=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class DevEvent(Base):
    """Real-time development event for the activity feed (SSE stream)."""

    __tablename__ = "dev_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    # work_item.updated, work_item.status_changed, comment.created,
    # code.committed, deployment.started, deployment.completed, sprint.updated
    entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False, index=True
    )
