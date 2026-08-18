"""Sprint velocity and burndown calculator (Phase 2)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sprint import Sprint, SprintItem, SprintItemStatus, SprintStatus
from app.models.work_item import WorkItem


class SprintVelocityCalculator:
    """Calculate sprint velocity and burndown."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _load_sprint(self, sprint_id: uuid.UUID) -> Sprint | None:
        return (
            await self.db.execute(select(Sprint).where(Sprint.id == sprint_id))
        ).scalar_one_or_none()

    async def _load_items(self, sprint_id: uuid.UUID) -> list[SprintItem]:
        return list(
            (
                await self.db.execute(
                    select(SprintItem).where(SprintItem.sprint_id == sprint_id)
                )
            ).scalars().all()
        )

    async def _work_item_map(self, items: list[SprintItem]) -> dict[uuid.UUID, WorkItem]:
        """Batch-load the work items referenced by sprint items."""
        wi_ids = {item.work_item_id for item in items if item.work_item_id}
        if not wi_ids:
            return {}
        rows = (
            await self.db.execute(select(WorkItem).where(WorkItem.id.in_(wi_ids)))
        ).scalars().all()
        return {wi.id: wi for wi in rows}

    @staticmethod
    def _point_total(
        items: list[SprintItem], wi_map: dict[uuid.UUID, WorkItem]
    ) -> float:
        """Sum the estimated points across a sprint's items."""
        total = 0.0
        for item in items:
            if item.work_item_id is None:
                continue
            wi = wi_map.get(item.work_item_id)
            if wi:
                total += wi.original_estimate or 1.0  # default to 1 if unset
        return total

    @staticmethod
    def _completed_points(
        items: list[SprintItem], wi_map: dict[uuid.UUID, WorkItem]
    ) -> float:
        """Points of done sprint items."""
        total = 0.0
        for item in items:
            if item.status != SprintItemStatus.done.value:
                continue
            if item.work_item_id is None:
                continue
            wi = wi_map.get(item.work_item_id)
            if wi:
                total += wi.original_estimate or 1.0
        return total

    async def get_sprint_velocity(self, sprint_id: uuid.UUID) -> dict[str, Any]:
        """Get velocity for a single sprint: planned vs completed story points."""
        sprint = await self._load_sprint(sprint_id)
        if not sprint:
            return {"error": "Sprint not found"}

        items = await self._load_items(sprint_id)
        wi_map = await self._work_item_map(items)

        planned_points = self._point_total(items, wi_map)
        completed_points = self._completed_points(items, wi_map)
        completion_rate = (completed_points / planned_points * 100) if planned_points > 0 else 0

        return {
            "sprint_id": str(sprint_id),
            "sprint_name": sprint.name,
            "planned_points": planned_points,
            "completed_points": completed_points,
            "completion_rate_pct": round(completion_rate, 1),
            "total_items": len(items),
            "completed_items": sum(
                1 for i in items if i.status == SprintItemStatus.done.value
            ),
        }

    async def get_velocity_trend(
        self, project_id: uuid.UUID, sprint_count: int = 6
    ) -> dict[str, Any]:
        """Get velocity trend over the last N completed sprints."""
        stmt = (
            select(Sprint)
            .where(
                and_(
                    Sprint.project_id == project_id,
                    Sprint.status == SprintStatus.completed.value,
                )
            )
            .order_by(Sprint.end_date.desc())
            .limit(sprint_count)
        )
        result = await self.db.execute(stmt)
        sprints = result.scalars().all()

        trend = []
        for sprint in reversed(sprints):  # oldest first
            velocity = await self.get_sprint_velocity(sprint.id)
            trend.append(
                {
                    "sprint_id": str(sprint.id),
                    "sprint_name": sprint.name,
                    "planned_points": velocity.get("planned_points", 0),
                    "completed_points": velocity.get("completed_points", 0),
                    "completion_rate_pct": velocity.get("completion_rate_pct", 0),
                    "end_date": sprint.end_date.isoformat() if sprint.end_date else None,
                }
            )

        # Calculate average velocity
        completed_values = [t["completed_points"] for t in trend]
        avg_velocity = sum(completed_values) / len(completed_values) if completed_values else 0

        return {
            "project_id": str(project_id),
            "sprints": trend,
            "avg_velocity": round(avg_velocity, 1),
        }

    @staticmethod
    def _remaining_points_on_day(
        items: list[SprintItem],
        wi_map: dict[uuid.UUID, WorkItem],
        day_end: datetime,
    ) -> float:
        """Points still open as of ``day_end``.

        A done item counts as remaining when its last update happened after
        ``day_end`` (i.e. it was completed later than this burndown day).
        """
        remaining = 0.0
        for item in items:
            if item.work_item_id is None:
                continue
            wi = wi_map.get(item.work_item_id)
            if not wi:
                continue
            points = wi.original_estimate or 1.0
            if item.status == SprintItemStatus.done.value:
                if wi.updated_at and wi.updated_at > day_end:
                    remaining += points
            else:
                remaining += points
        return remaining

    async def get_burndown(self, sprint_id: uuid.UUID) -> dict[str, Any]:
        """Get sprint burndown: daily remaining points vs ideal line."""
        sprint = await self._load_sprint(sprint_id)
        if not sprint:
            return {"error": "Sprint not found"}

        items = await self._load_items(sprint_id)
        wi_map = await self._work_item_map(items)
        total_points = self._point_total(items, wi_map)

        if not sprint.start_date or not sprint.end_date:
            return {"error": "Sprint missing start/end dates"}

        sprint_days = (sprint.end_date - sprint.start_date).days + 1
        ideal_step = total_points / sprint_days if sprint_days > 0 else 0

        daily = []
        for day_offset in range(sprint_days):
            day_date = sprint.start_date + timedelta(days=day_offset)
            day_end = datetime.combine(day_date, datetime.max.time())
            remaining = self._remaining_points_on_day(items, wi_map, day_end)
            ideal_remaining = max(0, total_points - (ideal_step * (day_offset + 1)))
            daily.append(
                {
                    "date": day_date.isoformat(),
                    "day": day_offset + 1,
                    "remaining": remaining,
                    "ideal": round(ideal_remaining, 1),
                }
            )

        return {
            "sprint_id": str(sprint_id),
            "sprint_name": sprint.name,
            "total_points": total_points,
            "sprint_days": sprint_days,
            "daily": daily,
        }
