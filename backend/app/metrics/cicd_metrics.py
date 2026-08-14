"""CI/CD integration metrics: build duration, success rate (Phase 4).

Derives metrics from the ``integration_events`` table populated by the
existing CI webhook handlers (Jenkins/GitHub Actions build events).
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.integration import Integration, IntegrationEvent, IntegrationEventType
from app.metrics.percentile import stats_summary


class CICDMetricsCalculator:
    """Calculate CI/CD build and deployment metrics from integration events."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate(
        self, project_id: uuid.UUID, days: int = 30
    ) -> dict[str, Any]:
        """Return all CI/CD metrics for a project."""
        builds = await self._build_metrics(project_id, days)
        deployments = await self._deployment_metrics(project_id, days)

        return {
            "project_id": str(project_id),
            "period_days": days,
            "builds": builds,
            "deployments": deployments,
        }

    @staticmethod
    def _empty_build_metrics() -> dict[str, Any]:
        return {
            "total_builds": 0,
            "success_rate_pct": None,
            "avg_duration_minutes": None,
            "daily": [],
            "summary": None,
        }

    @staticmethod
    def _consume_build_event(
        event: IntegrationEvent,
        build_starts: dict[str, datetime],
        build_durations: list[float],
        daily: dict[str, int],
    ) -> tuple[int, int]:
        """Fold one build event into the aggregates.

        Returns ``(succeeded_delta, failed_delta)`` for this event.
        """
        try:
            payload = json.loads(event.payload) if event.payload else {}
        except (json.JSONDecodeError, TypeError):
            payload = {}

        build_id = event.external_id or payload.get("build_id", "")
        if event.event_type == IntegrationEventType.build_started.value:
            if build_id:
                build_starts[build_id] = event.created_at
            return 0, 0

        # build_completed
        daily[event.created_at.strftime("%Y-%m-%d")] += 1
        status = payload.get("status", "").lower()
        if status in ("success", "successful", "passed"):
            succeeded, failed = 1, 0
        else:
            succeeded, failed = 0, 1

        if build_id and build_id in build_starts:
            duration_min = (event.created_at - build_starts[build_id]).total_seconds() / 60
            build_durations.append(duration_min)
            del build_starts[build_id]
        return succeeded, failed

    async def _build_metrics(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Measure build frequency, duration, and success rate.

        Uses ``build_started`` and ``build_completed`` events. Duration is
        computed by matching start and completion events by ``external_id``.
        """
        cutoff = datetime.now(UTC) - timedelta(days=days)
        integ_result = await self.db.execute(
            select(Integration.id).where(
                and_(
                    Integration.project_id == project_id,
                    Integration.integration_type.in_(["jenkins", "github_actions"]),
                    Integration.enabled.is_(True),
                )
            )
        )
        integration_ids = list(integ_result.scalars().all())
        if not integration_ids:
            return self._empty_build_metrics()

        result = await self.db.execute(
            select(IntegrationEvent)
            .where(
                and_(
                    IntegrationEvent.integration_id.in_(integration_ids),
                    IntegrationEvent.event_type.in_([
                        IntegrationEventType.build_started.value,
                        IntegrationEventType.build_completed.value,
                    ]),
                    IntegrationEvent.created_at >= cutoff,
                )
            )
            .order_by(IntegrationEvent.created_at)
        )
        events = result.scalars().all()

        build_starts: dict[str, datetime] = {}
        build_durations: list[float] = []
        succeeded = 0
        failed = 0
        total = 0
        daily: dict[str, int] = defaultdict(int)

        for event in events:
            succeeded_delta, failed_delta = self._consume_build_event(
                event, build_starts, build_durations, daily
            )
            if event.event_type == IntegrationEventType.build_completed.value:
                total += 1
                succeeded += succeeded_delta
                failed += failed_delta

        success_rate = (succeeded / total * 100) if total > 0 else None
        duration_summary = stats_summary(build_durations)

        return {
            "total_builds": total,
            "succeeded": succeeded,
            "failed": failed,
            "success_rate_pct": round(success_rate, 1) if success_rate is not None else None,
            "avg_duration_minutes": duration_summary["avg"],
            "median_duration_minutes": duration_summary["p50"],
            "p95_duration_minutes": duration_summary["p95"],
            "running_builds": len(build_starts),
            "daily": [{"date": k, "count": v} for k, v in sorted(daily.items())],
            "summary": duration_summary,
        }

    async def _deployment_metrics(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Measure deployment frequency and success from release events.

        Reuses the ``releases`` table if available, falling back to
        integration events with ``custom`` type and deploy-related keywords.
        """
        cutoff = datetime.now(UTC) - timedelta(days=days)

        # Try releases table first
        try:
            from app.models.release import Release

            rel_stmt = (
                select(func.count(Release.id))
                .where(
                    and_(
                        Release.project_id == project_id,
                        Release.created_at >= cutoff,
                    )
                )
            )
            release_count = (await self.db.execute(rel_stmt)).scalar() or 0
        except Exception:
            release_count = 0

        # Also check integration events for deploy signals
        integ_stmt = select(Integration.id).where(
            and_(
                Integration.project_id == project_id,
                Integration.enabled.is_(True),
            )
        )
        integ_result = await self.db.execute(integ_stmt)
        integration_ids = list(integ_result.scalars().all())

        deploy_events = 0
        if integration_ids:
            deploy_stmt = select(func.count(IntegrationEvent.id)).where(
                and_(
                    IntegrationEvent.integration_id.in_(integration_ids),
                    IntegrationEvent.event_type == IntegrationEventType.custom.value,
                    IntegrationEvent.created_at >= cutoff,
                    IntegrationEvent.payload.like("%deploy%"),
                )
            )
            deploy_events = (await self.db.execute(deploy_stmt)).scalar() or 0

        total_deployments = max(release_count, deploy_events)
        per_day = round(total_deployments / days, 2) if days > 0 else 0

        return {
            "total_deployments": total_deployments,
            "from_releases": release_count,
            "from_events": deploy_events,
            "per_day": per_day,
            "per_week": round(per_day * 7, 1),
        }
