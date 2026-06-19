"""Calculate cycle time metrics from audit logs.

Cycle time = time from first in_progress to done/closed.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.dev_metric import WorkItemMetric
from app.models.work_item import WorkItem


class CycleTimeCalculator:
    """Extract cycle time from audit log transitions."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate_for_work_item(self, work_item_id: uuid.UUID) -> float | None:
        """Return cycle time in hours for a single work item.

        Scans audit log for the first transition to in_progress and the
        last transition to done/closed.
        """
        stmt = (
            select(AuditLog)
            .where(
                and_(
                    AuditLog.entity_id == str(work_item_id),
                    AuditLog.entity_type == "work_item",
                    AuditLog.action == "status_changed",
                )
            )
            .order_by(AuditLog.created_at.asc())
        )
        result = await self.db.execute(stmt)
        logs = result.scalars().all()

        started: datetime | None = None
        completed: datetime | None = None

        for log in logs:
            if not log.changes:
                continue
            try:
                import json
                changes = json.loads(log.changes) if isinstance(log.changes, str) else log.changes
            except (json.JSONDecodeError, TypeError):
                continue

            old_val = changes.get("old_value") or changes.get("old")
            new_val = changes.get("new_value") or changes.get("new")

            if new_val in ("in_progress",) and started is None:
                started = log.created_at
            if new_val in ("done", "closed"):
                completed = log.created_at

        if started and completed:
            delta = completed - started
            return delta.total_seconds() / 3600.0
        return None

    async def calculate_for_project(
        self,
        project_id: uuid.UUID,
        days: int = 30,
    ) -> dict[str, Any]:
        """Calculate cycle time statistics for all completed items in a project.

        Returns dict with p50/p75/p90/p95/avg/count and daily breakdown.
        """
        from app.metrics.percentile import stats_summary

        cutoff = datetime.utcnow() - timedelta(days=days)
        stmt = (
            select(WorkItem)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    WorkItem.status.in_(["done", "closed"]),
                    WorkItem.updated_at >= cutoff,
                )
            )
        )
        result = await self.db.execute(stmt)
        items = result.scalars().all()

        cycle_times: list[float] = []
        daily: dict[str, list[float]] = defaultdict(list)

        for item in items:
            ct = await self.calculate_for_work_item(item.id)
            if ct is not None:
                cycle_times.append(ct)
                day_key = item.updated_at.strftime("%Y-%m-%d") if item.updated_at else ""
                if day_key:
                    daily[day_key].append(ct)

        summary = stats_summary(cycle_times)
        daily_list = [
            {"date": k, **stats_summary(v)}
            for k, v in sorted(daily.items())
        ]

        return {
            "project_id": str(project_id),
            "period_days": days,
            "summary": summary,
            "daily": daily_list,
        }

    async def backfill_metrics(self, project_id: uuid.UUID | None = None) -> int:
        """Write WorkItemMetric rows for all completed items missing metrics."""
        stmt = select(WorkItem).where(WorkItem.status.in_(["done", "closed"]))
        if project_id:
            stmt = stmt.where(WorkItem.project_id == project_id)
        result = await self.db.execute(stmt)
        items = result.scalars().all()

        count = 0
        for item in items:
            # Check if metric already exists
            existing = await self.db.execute(
                select(WorkItemMetric).where(
                    and_(
                        WorkItemMetric.work_item_id == item.id,
                        WorkItemMetric.metric_type == "cycle_time",
                    )
                )
            )
            if existing.scalar_one_or_none():
                continue

            ct = await self.calculate_for_work_item(item.id)
            if ct is not None:
                metric = WorkItemMetric(
                    work_item_id=item.id,
                    metric_type="cycle_time",
                    value_hours=ct,
                    metric_date=item.updated_at,
                )
                self.db.add(metric)
                count += 1

        await self.db.commit()
        return count
