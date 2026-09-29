"""Throughput = count of completed work items per time period."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem
from app.work_items.categories import statuses_in_category


class ThroughputCalculator:
    """Calculate throughput metrics."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate_for_project(
        self,
        project_id: uuid.UUID,
        days: int = 30,
        period: str = "week",
    ) -> dict[str, Any]:
        """Calculate throughput with trend comparison.

        Args:
            period: 'day' or 'week'
        """
        # Current period
        cutoff = datetime.now(UTC) - timedelta(days=days)
        prev_cutoff = cutoff - timedelta(days=days)

        # Current period items
        stmt = (
            select(WorkItem)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    WorkItem.status.in_(sorted(statuses_in_category("done"))),
                    WorkItem.updated_at >= cutoff,
                )
            )
            .order_by(WorkItem.updated_at)
        )
        result = await self.db.execute(stmt)
        current_items = result.scalars().all()

        # Previous period items
        stmt_prev = (
            select(func.count())
            .select_from(WorkItem)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    WorkItem.status.in_(sorted(statuses_in_category("done"))),
                    WorkItem.updated_at >= prev_cutoff,
                    WorkItem.updated_at < cutoff,
                )
            )
        )
        result_prev = await self.db.execute(stmt_prev)
        prev_count = result_prev.scalar() or 0

        current_count = len(current_items)
        trend_pct = (
            ((current_count - prev_count) / prev_count * 100)
            if prev_count > 0
            else (100.0 if current_count > 0 else 0.0)
        )

        # Daily breakdown
        daily: dict[str, int] = defaultdict(int)
        for item in current_items:
            if item.updated_at:
                day_key = item.updated_at.strftime("%Y-%m-%d")
                daily[day_key] += 1

        daily_list = [
            {"date": k, "count": v} for k, v in sorted(daily.items())
        ]

        # By type breakdown
        by_type: dict[str, int] = defaultdict(int)
        for item in current_items:
            by_type[item.type or "unknown"] += 1

        return {
            "project_id": str(project_id),
            "period_days": days,
            "current_count": current_count,
            "previous_count": prev_count,
            "trend_pct": round(trend_pct, 1),
            "daily": daily_list,
            "by_type": dict(by_type),
        }
