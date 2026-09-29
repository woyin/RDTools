"""Defect analysis service: metrics, trends, distributions."""

import uuid
from datetime import date, timedelta

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger
from app.models.work_item import WorkItem

logger = get_logger("app.defect_analysis.service")
from app.defect_analysis.schemas import (
    DefectDistribution,
    DefectMetrics,
    DefectTrend,
    DefectTrendPoint,
)


class DefectAnalysisService:
    """Business logic for defect analytics."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_metrics(self, project_id: uuid.UUID) -> DefectMetrics:
        """Calculate defect metrics for a project."""
        logger.debug("Computing defect metrics for project %s", project_id)
        # Single GROUP BY query replaces four separate COUNT queries.
        # JR-M06: defects are work_items with type=bug; the JR-M05 status
        # mapping folds open/triaged/reopened into needs_triage (or
        # ready_for_planning), in_review into needs_validation, and
        # resolved into done — these sets keep the old bucket parity.
        _OPEN_STATUSES = {
            "needs_triage", "ready_for_planning", "in_progress", "needs_validation",
        }
        rows = (
            await self.db.execute(
                select(WorkItem.status, func.count(WorkItem.id))
                .where(
                    WorkItem.project_id == project_id,
                    WorkItem.type == "bug",
                )
                .group_by(WorkItem.status)
            )
        ).all()
        total = 0
        open_count = 0
        resolved_count = 0
        closed_count = 0
        for status, cnt in rows:
            total += cnt
            if status == "done":
                resolved_count = cnt
            elif status == "closed":
                closed_count = cnt
            elif status in _OPEN_STATUSES:
                open_count += cnt

        # Average resolution days (resolved/closed bugs)
        avg_result = await self.db.execute(
            select(
                func.avg(
                    func.julianday(WorkItem.updated_at) - func.julianday(WorkItem.created_at)
                )
            ).where(
                WorkItem.project_id == project_id,
                WorkItem.type == "bug",
                WorkItem.status.in_(["done", "closed"]),
            )
        )
        avg_days = avg_result.scalar() or 0.0

        return DefectMetrics(
            project_id=project_id,
            total_defects=total,
            open_defects=open_count,
            resolved_defects=resolved_count,
            closed_defects=closed_count,
            avg_resolution_days=round(float(avg_days), 1),
        )

    async def get_trend(
        self, project_id: uuid.UUID, days: int = 30
    ) -> DefectTrend:
        """Get daily defect open/resolved trend for the last N days."""
        start_date = date.today() - timedelta(days=days)

        # Get bugs created or updated in the window (bounded by start_date).
        bugs_result = await self.db.execute(
            select(WorkItem).where(
                WorkItem.project_id == project_id,
                WorkItem.type == "bug",
                WorkItem.updated_at >= start_date,
            )
        )
        bugs = bugs_result.scalars().all()

        trend: list[DefectTrendPoint] = []
        cumulative_open = 0

        for i in range(days + 1):
            day = start_date + timedelta(days=i)

            opened = 0
            resolved = 0
            for bug in bugs:
                bug_created = bug.created_at.date() if hasattr(bug.created_at, 'date') else bug.created_at
                if bug_created == day:
                    opened += 1
                bug_updated = bug.updated_at.date() if hasattr(bug.updated_at, 'date') else bug.updated_at
                if bug_updated == day and bug.status in ("done", "closed"):
                    resolved += 1

            cumulative_open += opened - resolved
            if cumulative_open < 0:
                cumulative_open = 0

            trend.append(
                DefectTrendPoint(
                    date=day,
                    opened=opened,
                    resolved=resolved,
                    cumulative_open=cumulative_open,
                )
            )

        return DefectTrend(project_id=project_id, trend=trend)

    async def get_distribution(self, project_id: uuid.UUID) -> DefectDistribution:
        """Get defect distribution by severity, status, and assignee."""
        bugs_result = await self.db.execute(
            select(WorkItem).where(
                WorkItem.project_id == project_id,
                WorkItem.type == "bug",
            )
        )
        bugs = bugs_result.scalars().all()

        by_severity: dict[str, int] = {}
        by_status: dict[str, int] = {}
        by_assignee: dict[str, int] = {}

        for bug in bugs:
            sev = bug.severity or "unspecified"
            by_severity[sev] = by_severity.get(sev, 0) + 1

            stat = bug.status or "unknown"
            by_status[stat] = by_status.get(stat, 0) + 1

            assignee = str(bug.owner_id) if bug.owner_id else "unassigned"
            by_assignee[assignee] = by_assignee.get(assignee, 0) + 1

        return DefectDistribution(
            project_id=project_id,
            by_severity=by_severity,
            by_status=by_status,
            by_assignee=by_assignee,
        )
