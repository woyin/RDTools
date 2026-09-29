"""WIP (Work-In-Progress) monitoring and bottleneck detection."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem
from app.work_items.categories import statuses_in_category

# Default WIP limits per status (configurable per project in future)
DEFAULT_WIP_LIMITS = {
    "needs_triage": 20,
    "needs_review": 15,
    "ready_for_planning": 20,
    "in_progress": 10,
    "needs_validation": 8,
}

# Threshold (days) for considering an item "stuck" in a status
STUCK_THRESHOLD_DAYS = 7


class WIPCalculator:
    """Calculate WIP status and detect bottlenecks."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_wip_status(
        self, project_id: uuid.UUID
    ) -> dict[str, Any]:
        """Return count of work items per status with WIP limit warnings."""
        stmt = (
            select(WorkItem.status, func.count(WorkItem.id))
            .where(WorkItem.project_id == project_id)
            .group_by(WorkItem.status)
        )
        result = await self.db.execute(stmt)
        rows = result.all()

        statuses = {}
        for status, count in rows:
            limit = DEFAULT_WIP_LIMITS.get(status, 0)
            statuses[status] = {
                "count": count,
                "wip_limit": limit,
                "over_limit": count > limit if limit > 0 else False,
            }

        return {
            "project_id": str(project_id),
            "statuses": statuses,
            "total": sum(s["count"] for s in statuses.values()),
        }

    async def detect_bottlenecks(
        self, project_id: uuid.UUID
    ) -> dict[str, Any]:
        """Identify bottlenecks: stuck items, overloaded statuses."""
        cutoff = datetime.now(UTC) - timedelta(days=STUCK_THRESHOLD_DAYS)

        # Items that haven't been updated in > threshold days and not done
        stmt = (
            select(WorkItem)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    WorkItem.status.notin_(sorted(statuses_in_category("done"))),
                    WorkItem.updated_at < cutoff,
                )
            )
            .order_by(WorkItem.updated_at)
        )
        result = await self.db.execute(stmt)
        stuck_items = result.scalars().all()

        # Group stuck items by status
        by_status: dict[str, list] = {}
        # DB datetime columns are naive; use a naive UTC now for the Python-side
        # subtraction so we don't mix offset-aware and offset-naive datetimes.
        now_naive = datetime.now(UTC).replace(tzinfo=None)
        for item in stuck_items:
            days_waiting = (now_naive - item.updated_at).days if item.updated_at else 0
            by_status.setdefault(item.status, []).append(
                {
                    "id": str(item.id),
                    "title": item.title,
                    "status": item.status,
                    "waiting_days": days_waiting,
                    "owner_id": str(item.owner_id) if item.owner_id else None,
                }
            )

        bottlenecks = []
        for status, items in by_status.items():
            avg_days = sum(i["waiting_days"] for i in items) / len(items) if items else 0
            bottlenecks.append(
                {
                    "status": status,
                    "count": len(items),
                    "avg_wait_days": round(avg_days, 1),
                    "oldest_item": items[0] if items else None,
                }
            )

        bottlenecks.sort(key=lambda b: b["count"], reverse=True)

        return {
            "project_id": str(project_id),
            "bottlenecks": bottlenecks,
            "total_stuck": len(stuck_items),
        }
