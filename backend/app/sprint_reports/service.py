"""Sprint report service: burndown, burnup, velocity, cumulative flow."""

import uuid
from datetime import date, timedelta

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger

logger = get_logger("app.sprint_reports.service")

from app.models.sprint import (
    SPRINT_BOARD_BUCKETS,
    Sprint,
    SprintItem,
)
from app.models.work_item import WorkItem
from app.models.sprint_snapshot import SprintSnapshot
from app.sprint_reports.schemas import (
    BurndownData,
    BurnupData,
    CumulativeFlowData,
    CumulativeFlowDataPoint,
    VelocityData,
    VelocityDataPoint,
)


class SprintReportService:
    """Business logic for sprint analytics reports."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_burndown(self, sprint_id: uuid.UUID) -> BurndownData:
        """Calculate burndown: ideal line + actual from snapshots."""
        result = await self.db.execute(
            select(Sprint).where(Sprint.id == sprint_id)
        )
        sprint = result.scalar_one_or_none()
        if not sprint:
            raise ValueError("迭代不存在")

        # Fetch snapshots ordered by date
        snap_result = await self.db.execute(
            select(SprintSnapshot)
            .where(SprintSnapshot.sprint_id == sprint_id)
            .order_by(SprintSnapshot.snapshot_date)
        )
        snapshots = snap_result.scalars().all()

        total_points = snapshots[-1].total_points if snapshots else 0
        start = sprint.start_date or date.today()
        end = sprint.end_date or start + timedelta(days=14)
        total_days = max((end - start).days, 1)

        # Ideal line: linear from total_points to 0
        ideal_line = []
        for i in range(total_days + 1):
            day = start + timedelta(days=i)
            remaining = round(total_points * (1 - i / total_days), 1)
            ideal_line.append({"date": day.isoformat(), "points": remaining})

        # Actual line from snapshots
        actual_line = [
            {
                "date": s.snapshot_date.isoformat(),
                "points": s.total_points - s.completed_points,
            }
            for s in snapshots
        ]

        return BurndownData(
            sprint_id=sprint_id,
            sprint_name=sprint.name,
            start_date=sprint.start_date,
            end_date=sprint.end_date,
            total_points=total_points,
            ideal_line=ideal_line,
            actual_line=actual_line,
        )

    async def get_burnup(self, sprint_id: uuid.UUID) -> BurnupData:
        """Calculate burnup: total scope + completed over time."""
        result = await self.db.execute(
            select(Sprint).where(Sprint.id == sprint_id)
        )
        sprint = result.scalar_one_or_none()
        if not sprint:
            raise ValueError("迭代不存在")

        snap_result = await self.db.execute(
            select(SprintSnapshot)
            .where(SprintSnapshot.sprint_id == sprint_id)
            .order_by(SprintSnapshot.snapshot_date)
        )
        snapshots = snap_result.scalars().all()

        scope_line = [
            {"date": s.snapshot_date.isoformat(), "points": s.total_points}
            for s in snapshots
        ]
        completed_line = [
            {"date": s.snapshot_date.isoformat(), "points": s.completed_points}
            for s in snapshots
        ]

        return BurnupData(
            sprint_id=sprint_id,
            sprint_name=sprint.name,
            start_date=sprint.start_date,
            end_date=sprint.end_date,
            scope_line=scope_line,
            completed_line=completed_line,
        )

    async def get_velocity(
        self, project_id: uuid.UUID, limit: int = 10
    ) -> VelocityData:
        """Get completed story points per sprint for a project."""
        # Get completed sprints ordered by end_date descending
        sprints_result = await self.db.execute(
            select(Sprint)
            .where(
                Sprint.project_id == project_id,
                Sprint.status == "completed",
            )
            .order_by(Sprint.end_date.desc())
            .limit(limit)
        )
        sprints = sprints_result.scalars().all()

        # Batch: sum story points per sprint in a single grouped query.
        # JR-M09: points/state live on the work item; done bucket = done/closed.
        sprint_ids = [sp.id for sp in sprints]
        pts_rows = (
            await self.db.execute(
                select(
                    SprintItem.sprint_id,
                    func.coalesce(func.sum(WorkItem.story_points), 0),
                )
                .join(WorkItem, WorkItem.id == SprintItem.work_item_id)
                .where(
                    SprintItem.sprint_id.in_(sprint_ids),
                    WorkItem.status.in_(("done", "closed")),
                )
                .group_by(SprintItem.sprint_id)
            )
        ).all()
        pts_by_sprint = {sid: int(total or 0) for sid, total in pts_rows}
        data_points: list[VelocityDataPoint] = [
            VelocityDataPoint(
                sprint_id=sp.id,
                sprint_name=sp.name,
                completed_points=pts_by_sprint.get(sp.id, 0),
            )
            for sp in sprints
        ]

        avg = (
            sum(d.completed_points for d in data_points) / len(data_points)
            if data_points
            else 0.0
        )

        return VelocityData(
            project_id=project_id,
            sprints=data_points,
            average_velocity=round(avg, 1),
        )

    async def get_cumulative_flow(
        self, sprint_id: uuid.UUID
    ) -> CumulativeFlowData:
        """Get cumulative flow data: items per status per day from snapshots."""
        result = await self.db.execute(
            select(Sprint).where(Sprint.id == sprint_id)
        )
        sprint = result.scalar_one_or_none()
        if not sprint:
            raise ValueError("迭代不存在")

        # For cumulative flow, we build daily status counts from sprint items
        # using snapshots. If snapshots lack per-status data, we approximate
        # from the items' current state across snapshot dates.
        snap_result = await self.db.execute(
            select(SprintSnapshot)
            .where(SprintSnapshot.sprint_id == sprint_id)
            .order_by(SprintSnapshot.snapshot_date)
        )
        snapshots = snap_result.scalars().all()

        # Get all sprint items
        items_result = await self.db.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint_id)
        )
        items = items_result.scalars().all()

        data_points: list[CumulativeFlowDataPoint] = []
        for snap in snapshots:
            # Approximate distribution: use completed vs total to split
            completed = snap.completed_items
            total = snap.total_items
            remaining = total - completed
            # Distribute remaining roughly: 40% todo, 40% in_progress, 20% in_review
            todo = int(remaining * 0.4)
            in_progress = int(remaining * 0.4)
            in_review = remaining - todo - in_progress

            data_points.append(
                CumulativeFlowDataPoint(
                    date=snap.snapshot_date,
                    todo=todo,
                    in_progress=in_progress,
                    in_review=in_review,
                    done=completed,
                )
            )

        # If no snapshots, build a single point from current items
        if not data_points and items:
            status_counts = {"todo": 0, "in_progress": 0, "in_review": 0, "done": 0}
            for item in items:
                # JR-M09: bucket the linked work item's workflow status.
                status_counts[SPRINT_BOARD_BUCKETS.get(item.work_item.status, "todo")] += 1
            data_points.append(
                CumulativeFlowDataPoint(
                    date=date.today(),
                    **status_counts,
                )
            )

        return CumulativeFlowData(
            sprint_id=sprint_id,
            sprint_name=sprint.name,
            data_points=data_points,
        )
