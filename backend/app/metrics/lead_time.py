"""Lead time = time from work item creation to completion."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem
from app.metrics.percentile import stats_summary
from app.work_items.categories import statuses_in_category


class LeadTimeCalculator:
    """Calculate lead time metrics for work items."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate_for_work_item(self, work_item_id: uuid.UUID) -> float | None:
        """Return lead time in hours from created_at to done/closed."""
        result = await self.db.execute(
            select(WorkItem).where(WorkItem.id == work_item_id)
        )
        item = result.scalar_one_or_none()
        if not item or item.status not in statuses_in_category("done"):
            return None
        if not item.created_at or not item.updated_at:
            return None

        delta = item.updated_at - item.created_at
        return delta.total_seconds() / 3600.0

    async def calculate_for_project(
        self, project_id: uuid.UUID, days: int = 30
    ) -> dict[str, Any]:
        """Calculate lead time stats for all completed items in a project."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        stmt = select(WorkItem).where(
            and_(
                WorkItem.project_id == project_id,
                WorkItem.status.in_(sorted(statuses_in_category("done"))),
                WorkItem.updated_at >= cutoff,
            )
        )
        result = await self.db.execute(stmt)
        items = result.scalars().all()

        lead_times: list[float] = []
        by_type: dict[str, list[float]] = defaultdict(list)
        daily: dict[str, list[float]] = defaultdict(list)

        for item in items:
            if item.created_at and item.updated_at:
                lt = (item.updated_at - item.created_at).total_seconds() / 3600.0
                lead_times.append(lt)
                by_type[item.type or "unknown"].append(lt)
                day_key = item.updated_at.strftime("%Y-%m-%d")
                daily[day_key].append(lt)

        summary = stats_summary(lead_times)
        breakdown_by_type = {
            t: stats_summary(times) for t, times in by_type.items()
        }
        daily_list = [
            {"date": k, **stats_summary(v)} for k, v in sorted(daily.items())
        ]

        return {
            "project_id": str(project_id),
            "period_days": days,
            "summary": summary,
            "breakdown_by_type": breakdown_by_type,
            "daily": daily_list,
        }
