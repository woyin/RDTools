"""Calculate cycle time metrics from audit logs.

Cycle time = time from first in_progress to done/closed.
"""

from __future__ import annotations

import uuid
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Sequence

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.dev_metric import WorkItemMetric
from app.models.work_item import WorkItem


class CycleTimeCalculator:
    """Extract cycle time from audit log transitions."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate_for_work_item(
        self, work_item_id: uuid.UUID
    ) -> float | None:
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
        return self._cycle_from_logs(logs)

    @staticmethod
    def _cycle_from_logs(logs: Sequence[AuditLog]) -> float | None:
        """Compute cycle time (hours) from a work item's status-change logs.

        Pure function: takes pre-fetched logs so callers can batch-load audit
        entries and avoid an N+1 when computing cycle time for many items.
        """
        started: datetime | None = None
        completed: datetime | None = None

        for log in logs:
            if not log.changes:
                continue
            try:
                changes = (
                    json.loads(log.changes)
                    if isinstance(log.changes, str)
                    else log.changes
                )
            except (json.JSONDecodeError, TypeError):
                continue

            # Status transitions are stored as {old, new} or {old_value, new_value}.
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

        cutoff = datetime.now(UTC) - timedelta(days=days)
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

        # Batch-load all relevant audit logs in one query to avoid an N+1:
        # previously we ran one SELECT per work item inside the loop below.
        item_ids = [item.id for item in items]
        logs_by_entity: dict[str, list[AuditLog]] = defaultdict(list)
        if item_ids:
            logs_stmt = (
                select(AuditLog)
                .where(
                    and_(
                        AuditLog.entity_type == "work_item",
                        AuditLog.action == "status_changed",
                        AuditLog.entity_id.in_([str(i) for i in item_ids]),
                    )
                )
                .order_by(AuditLog.created_at.asc())
            )
            for log in (await self.db.execute(logs_stmt)).scalars().all():
                logs_by_entity[log.entity_id].append(log)

        cycle_times: list[float] = []
        daily: dict[str, list[float]] = defaultdict(list)

        for item in items:
            ct = self._cycle_from_logs(logs_by_entity.get(str(item.id), []))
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

        # Batch-load existing cycle_time metric keys so we skip already-computed
        # items without one SELECT per item.
        existing_stmt = select(WorkItemMetric.work_item_id).where(
            WorkItemMetric.metric_type == "cycle_time"
        )
        existing_ids = {
            row[0] for row in (await self.db.execute(existing_stmt)).all()
        }

        # Batch-load audit logs once for all candidate items.
        item_ids = [item.id for item in items if item.id not in existing_ids]
        logs_by_entity: dict[str, list[AuditLog]] = defaultdict(list)
        if item_ids:
            logs_stmt = (
                select(AuditLog)
                .where(
                    and_(
                        AuditLog.entity_type == "work_item",
                        AuditLog.action == "status_changed",
                        AuditLog.entity_id.in_([str(i) for i in item_ids]),
                    )
                )
                .order_by(AuditLog.created_at.asc())
            )
            for log in (await self.db.execute(logs_stmt)).scalars().all():
                logs_by_entity[log.entity_id].append(log)

        count = 0
        for item in items:
            if item.id in existing_ids:
                continue

            ct = self._cycle_from_logs(logs_by_entity.get(str(item.id), []))
            if ct is not None:
                metric = WorkItemMetric(
                    work_item_id=item.id,
                    project_id=item.project_id,
                    metric_type="cycle_time",
                    # Cycle time is computed in hours; persist as seconds.
                    value_seconds=ct * 3600.0,
                    completed_at=item.updated_at,
                )
                self.db.add(metric)
                count += 1

        await self.db.commit()
        return count
