"""DORA Four Key Metrics calculator (Phase 2)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.release import Release, ReleaseStatus
from app.models.work_item import WorkItem
from app.metrics.percentile import stats_summary


class DORACalculator:
    """Calculate the four DORA metrics for a project."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate(
        self, project_id: uuid.UUID, days: int = 90
    ) -> dict[str, Any]:
        df = await self._deployment_frequency(project_id, days)
        lt = await self._lead_time_for_changes(project_id, days)
        cfr = await self._change_failure_rate(project_id, days)
        mttr = await self._time_to_restore(project_id, days)
        level = self._classify(df, lt, cfr, mttr)

        return {
            "project_id": str(project_id),
            "period_days": days,
            "deployment_frequency": df,
            "lead_time_for_changes": lt,
            "change_failure_rate": cfr,
            "time_to_restore": mttr,
            "performance_level": level,
        }

    async def _deployment_frequency(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Deployments per period (uses releases marked released)."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        stmt = select(Release).where(
            and_(
                Release.project_id == project_id,
                Release.status == ReleaseStatus.released.value,
                Release.released_at >= cutoff,
            )
        )
        result = await self.db.execute(stmt)
        releases = result.scalars().all()

        count = len(releases)
        per_day = count / days if days > 0 else 0

        daily: dict[str, int] = defaultdict(int)
        for r in releases:
            if r.released_at:
                daily[r.released_at.strftime("%Y-%m-%d")] += 1

        return {
            "count": count,
            "per_day": round(per_day, 2),
            "per_week": round(per_day * 7, 1),
            "daily": [{"date": k, "count": v} for k, v in sorted(daily.items())],
        }

    async def _lead_time_for_changes(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Median time from work item creation to release."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        # Join work_items to releases via release_items
        from app.models.release import ReleaseItem

        stmt = (
            select(WorkItem, Release)
            .join(ReleaseItem, ReleaseItem.work_item_id == WorkItem.id)
            .join(Release, ReleaseItem.release_id == Release.id)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    Release.released_at >= cutoff,
                    WorkItem.created_at.is_not(None),
                )
            )
        )
        result = await self.db.execute(stmt)
        rows = result.all()

        lead_times: list[float] = []
        for wi, rel in rows:
            if wi.created_at and rel.released_at:
                delta_hours = (rel.released_at - wi.created_at).total_seconds() / 3600
                lead_times.append(delta_hours)

        summary = stats_summary(lead_times)
        return {
            "median_hours": summary["p50"],
            "median_days": round(summary["p50"] / 24, 1) if summary["p50"] else None,
            "summary": summary,
        }

    async def _change_failure_rate(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Percentage of releases that resulted in critical/high issues."""
        cutoff = datetime.now(UTC) - timedelta(days=days)

        # Total releases
        rel_stmt = select(Release).where(
            and_(
                Release.project_id == project_id,
                Release.released_at >= cutoff,
            )
        )
        rel_result = await self.db.execute(rel_stmt)
        releases = rel_result.scalars().all()
        total_releases = len(releases)

        if total_releases == 0:
            return {"rate_pct": 0, "failed_count": 0, "total_releases": 0}

        # Batch: fetch candidate failure issues once, then match per release in memory.
        # Batch: fetch candidate failure defects once, then match per release
        # in memory. JR-M06: defects are work_items with type=bug — the JR-M05
        # merge folded issue_type bug and incident into that type (incidents
        # keep an "incident" label), so one type filter preserves parity.
        release_times = [r.released_at for r in releases if r.released_at]
        earliest = min(release_times)
        latest = max(release_times) + timedelta(days=7)
        issue_stmt = select(WorkItem.created_at).where(
            and_(
                WorkItem.project_id == project_id,
                WorkItem.created_at >= earliest,
                WorkItem.created_at <= latest,
                WorkItem.type == "bug",
            )
        )
        issue_times = [row[0] for row in (await self.db.execute(issue_stmt)).all()]

        failed = 0
        for rel in releases:
            if not rel.released_at:
                continue
            window_end = rel.released_at + timedelta(days=7)
            if any(rel.released_at <= it <= window_end for it in issue_times):
                failed += 1

        rate = (failed / total_releases * 100) if total_releases > 0 else 0
        return {
            "rate_pct": round(rate, 1),
            "failed_count": failed,
            "total_releases": total_releases,
        }

    async def _time_to_restore(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Median time to resolve critical/high defects.

        JR-M06: reads work items. Severity values are carried over verbatim
        from issues (JR-M05), and resolved/closed issues map to done/closed
        work items, so the filter keeps parity with the old Issue-based query
        (including its literal severity values).
        """
        cutoff = datetime.now(UTC) - timedelta(days=days)
        stmt = select(WorkItem).where(
            and_(
                WorkItem.project_id == project_id,
                WorkItem.severity.in_(["critical", "high"]),
                WorkItem.created_at >= cutoff,
                WorkItem.status.in_(["done", "closed"]),
            )
        )
        result = await self.db.execute(stmt)
        issues = result.scalars().all()

        restore_times: list[float] = []
        for issue in issues:
            if issue.created_at and issue.updated_at:
                delta_hours = (issue.updated_at - issue.created_at).total_seconds() / 3600
                restore_times.append(delta_hours)

        summary = stats_summary(restore_times)
        return {
            "median_hours": summary["p50"],
            "median_days": round(summary["p50"] / 24, 1) if summary["p50"] else None,
            "summary": summary,
        }

    @staticmethod
    def _band_score(value: float | None, bands: tuple[tuple[float, int], ...]) -> int:
        """Score a metric against ascending ``(threshold, score)`` bands.

        The first band whose threshold ``value`` is strictly below wins;
        ``None`` values (no data) score nothing.
        """
        if value is None:
            return 0
        for threshold, score in bands:
            if value < threshold:
                return score
        return 0

    @staticmethod
    def _level_for(score: int) -> str:
        """Map a cumulative DORA score to an EL/High/Medium/Low label."""
        if score >= 11:
            return "elite"
        if score >= 8:
            return "high"
        if score >= 5:
            return "medium"
        return "low"

    @staticmethod
    def _classify(df: dict, lt: dict, cfr: dict, mttr: dict) -> str:
        """Classify performance level: elite, high, medium, low."""
        score = 0

        # Deployment frequency: elite/high/medium bands.
        if df["per_day"] >= 1:
            score += 3
        elif df["per_week"] >= 1:
            score += 2
        elif df["count"] > 0:
            score += 1

        # Lead time (median days), failure rate, and MTTR share the same
        # ascending-band shape.
        score += DORACalculator._band_score(
            lt.get("median_days"), ((1, 3), (8, 2), (31, 1))
        )
        score += DORACalculator._band_score(
            cfr.get("rate_pct", 100), ((5, 3), (15, 2), (30, 1))
        )
        score += DORACalculator._band_score(
            mttr.get("median_hours"), ((1, 3), (24, 2), (168, 1))
        )

        return DORACalculator._level_for(score)
