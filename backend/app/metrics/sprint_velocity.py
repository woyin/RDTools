"""Sprint velocity and burndown calculator (Phase 2)."""

from __future__ import annotations

import uuid
from collections import defaultdict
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

    async def get_sprint_velocity(self, sprint_id: uuid.UUID) -> dict[str, Any]:
        """Get velocity for a single sprint: planned vs completed story points."""
        # Sprint details
        sprint_stmt = select(Sprint).where(Sprint.id == sprint_id)
        sprint_result = await self.db.execute(sprint_stmt)
        sprint = sprint_result.scalar_one_or_none()
        if not sprint:
            return {"error": "Sprint not found"}

        # Sprint items
        items_stmt = select(SprintItem).where(SprintItem.sprint_id == sprint_id)
        items_result = await self.db.execute(items_stmt)
        items = items_result.scalars().all()

        # Calculate story points (from linked work items)
        planned_points = 0
        completed_points = 0
        for item in items:
            # Try to get story points from work item
            if item.work_item_id:
                wi_stmt = select(WorkItem).where(WorkItem.id == item.work_item_id)
                wi_result = await self.db.execute(wi_stmt)
                wi = wi_result.scalar_one_or_none()
                if wi:
                    points = wi.original_estimate or 1  # default to 1 if not set
                    planned_points += points
                    if item.status in (SprintItemStatus.done.value, SprintItemStatus.closed.value):
                        completed_points += points

        completion_rate = (completed_points / planned_points * 100) if planned_points > 0 else 0

        return {
            "sprint_id": str(sprint_id),
            "sprint_name": sprint.name,
            "planned_points": planned_points,
            "completed_points": completed_points,
            "completion_rate_pct": round(completion_rate, 1),
            "total_items": len(items),
            "completed_items": sum(
                1 for i in items if i.status in (SprintItemStatus.done.value, SprintItemStatus.closed.value)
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

    async def get_burndown(self, sprint_id: uuid.UUID) -> dict[str, Any]:
        """Get sprint burndown: daily remaining points vs ideal line."""
        sprint_stmt = select(Sprint).where(Sprint.id == sprint_id)
        sprint_result = await self.db.execute(sprint_stmt)
        sprint = sprint_result.scalar_one_or_none()
        if not sprint:
            return {"error": "Sprint not found"}

        # Get sprint items
        items_stmt = select(SprintItem).where(SprintItem.sprint_id == sprint_id)
        items_result = await self.db.execute(items_stmt)
        items = items_result.scalars().all()

        # Calculate total planned points
        total_points = 0
        for item in items:
            if item.work_item_id:
                wi_stmt = select(WorkItem).where(WorkItem.id == item.work_item_id)
                wi_result = await self.db.execute(wi_stmt)
                wi = wi_result.scalar_one_or_none()
                if wi:
                    total_points += wi.original_estimate or 1

        if not sprint.start_date or not sprint.end_date:
            return {"error": "Sprint missing start/end dates"}

        # Build daily burndown
        sprint_days = (sprint.end_date - sprint.start_date).days + 1
        ideal_step = total_points / sprint_days if sprint_days > 0 else 0

        # For each day, calculate remaining points
        daily = []
        for day_offset in range(sprint_days):
            day_date = sprint.start_date + timedelta(days=day_offset)
            day_end = datetime.combine(day_date, datetime.max.time())

            remaining = 0
            for item in items:
                # Item is "remaining" if not completed by this day
                if item.work_item_id:
                    wi_stmt = select(WorkItem).where(WorkItem.id == item.work_item_id)
                    wi_result = await self.db.execute(wi_stmt)
                    wi = wi_result.scalar_one_or_none()
                    if wi:
                        points = wi.original_estimate or 1
                        # Check if completed by this day
                        if item.status in (SprintItemStatus.done.value, SprintItemStatus.closed.value):
                            if wi.updated_at and wi.updated_at > day_end:
                                remaining += points
                        else:
                            remaining += points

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
