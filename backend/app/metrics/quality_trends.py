"""Quality trends: defect density, escape rate, test coverage (Phase 2)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.test_case import TestCase
from app.models.test_run import TestRun, TestRunStatus
from app.models.work_item import WorkItem

# JR-M06: defects are work_items with type=bug (JR-M05 folded issue_type
# bug and incident into that type; incidents keep an "incident" label).
_DEFECT_FILTER = "bug"


class QualityTrendsCalculator:
    """Calculate quality trend metrics for a project."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate(
        self, project_id: uuid.UUID, days: int = 90
    ) -> dict[str, Any]:
        """Return all quality metrics for a project."""
        dd = await self._defect_density(project_id, days)
        der = await self._defect_escape_rate(project_id, days)
        tc = await self._test_coverage_trend(project_id, days)

        return {
            "project_id": str(project_id),
            "period_days": days,
            "defect_density": dd,
            "defect_escape_rate": der,
            "test_coverage_trend": tc,
        }

    async def _defect_density(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Count defects per week to measure density trends."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        prev_cutoff = cutoff - timedelta(days=days)

        stmt = (
            select(WorkItem)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    WorkItem.type == _DEFECT_FILTER,
                    WorkItem.created_at >= cutoff,
                )
            )
        )
        result = await self.db.execute(stmt)
        current_issues = result.scalars().all()

        stmt_prev = (
            select(func.count())
            .select_from(WorkItem)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    WorkItem.type == _DEFECT_FILTER,
                    WorkItem.created_at >= prev_cutoff,
                    WorkItem.created_at < cutoff,
                )
            )
        )
        prev_result = await self.db.execute(stmt_prev)
        prev_count = prev_result.scalar() or 0

        weekly: dict[str, int] = defaultdict(int)
        for issue in current_issues:
            if issue.created_at:
                week_start = issue.created_at - timedelta(
                    days=issue.created_at.weekday()
                )
                weekly[week_start.strftime("%Y-%m-%d")] += 1

        current_count = len(current_issues)
        trend_pct = (
            ((current_count - prev_count) / prev_count * 100)
            if prev_count > 0
            else (100.0 if current_count > 0 else 0.0)
        )

        return {
            "current_count": current_count,
            "previous_count": prev_count,
            "trend_pct": round(trend_pct, 1),
            "weekly": [
                {"week": k, "count": v} for k, v in sorted(weekly.items())
            ],
        }

    async def _defect_escape_rate(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Defects found in production vs found during development."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        stmt = (
            select(WorkItem)
            .where(
                and_(
                    WorkItem.project_id == project_id,
                    WorkItem.type == _DEFECT_FILTER,
                    WorkItem.created_at >= cutoff,
                )
            )
        )
        result = await self.db.execute(stmt)
        bugs = result.scalars().all()

        total = len(bugs)
        # "Escaped" = found after release (has release_id, meaning it was found
        # by users/customer post-release). Without detailed release data,
        # we approximate: bugs with severity critical/high are more likely escaped.
        escaped = sum(1 for b in bugs if b.severity in ("critical", "high"))

        rate = (escaped / total * 100) if total > 0 else 0
        return {
            "rate_pct": round(rate, 1),
            "escaped_count": escaped,
            "total_defects": total,
        }

    async def _test_coverage_trend(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Track test case creation trend (proxy for coverage)."""
        cutoff = datetime.now(UTC) - timedelta(days=days)

        stmt = (
            select(TestCase)
            .where(
                and_(
                    TestCase.project_id == project_id,
                    TestCase.created_at >= cutoff,
                )
            )
        )
        result = await self.db.execute(stmt)
        test_cases = result.scalars().all()

        total_tests = len(test_cases)

        # Count test runs
        run_stmt = (
            select(func.count(TestRun.id))
            .where(
                and_(
                    TestRun.project_id == project_id,
                    TestRun.status == TestRunStatus.completed.value,
                    TestRun.created_at >= cutoff,
                )
            )
        )
        run_result = await self.db.execute(run_stmt)
        completed_runs = run_result.scalar() or 0

        # Weekly breakdown of test creation
        weekly: dict[str, int] = defaultdict(int)
        for tc in test_cases:
            if tc.created_at:
                week_start = tc.created_at - timedelta(days=tc.created_at.weekday())
                weekly[week_start.strftime("%Y-%m-%d")] += 1

        return {
            "total_test_cases": total_tests,
            "completed_test_runs": completed_runs,
            "weekly": [
                {"week": k, "count": v} for k, v in sorted(weekly.items())
            ],
        }
