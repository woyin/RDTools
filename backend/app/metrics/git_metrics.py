"""Git integration metrics: code review speed, commit frequency (Phase 4).

Derives metrics from the ``integration_events`` table populated by the
existing Git webhook handlers (GitHub/GitLab push + pull_request events).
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


def _parse_event_payload(event: IntegrationEvent) -> dict:
    try:
        return json.loads(event.payload) if event.payload else {}
    except (json.JSONDecodeError, TypeError):
        return {}


class GitMetricsCalculator:
    """Calculate code review and commit metrics from Git integration events."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate(
        self, project_id: uuid.UUID, days: int = 30
    ) -> dict[str, Any]:
        """Return all Git-related metrics for a project."""
        review = await self._code_review_metrics(project_id, days)
        commits = await self._commit_metrics(project_id, days)
        pr_throughput = await self._pr_throughput(project_id, days)

        return {
            "project_id": str(project_id),
            "period_days": days,
            "code_review": review,
            "commits": commits,
            "pull_requests": pr_throughput,
        }

    @staticmethod
    def _consume_pr_event(
        event: IntegrationEvent,
        pr_opened: dict[str, datetime],
        review_durations: list[float],
    ) -> None:
        """Fold one PR event into the open/merge timeline."""
        payload = _parse_event_payload(event)

        pr_id = payload.get("pr_number") or event.external_id or ""
        if event.event_type == IntegrationEventType.pull_request.value:
            action = payload.get("action", "")
            if action in ("opened", "reopened") and pr_id:
                pr_opened[pr_id] = event.created_at
        elif event.event_type == IntegrationEventType.pull_request_merge.value:
            if pr_id and pr_id in pr_opened:
                duration = (event.created_at - pr_opened[pr_id]).total_seconds() / 3600
                review_durations.append(duration)
                del pr_opened[pr_id]

    async def _code_review_metrics(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Measure code review speed: time from PR open to PR merge/close.

        Uses ``pull_request`` and ``pull_request_merge`` events. The review
        duration is computed from the event payloads' timestamps.
        """
        cutoff = datetime.now(UTC) - timedelta(days=days)
        integ_result = await self.db.execute(
            select(Integration.id).where(
                and_(
                    Integration.project_id == project_id,
                    Integration.integration_type.in_(["github", "gitlab"]),
                    Integration.enabled.is_(True),
                )
            )
        )
        integration_ids = [r for r in integ_result.scalars().all()]
        if not integration_ids:
            return {
                "avg_review_hours": None,
                "review_count": 0,
                "summary": None,
            }

        result = await self.db.execute(
            select(IntegrationEvent)
            .where(
                and_(
                    IntegrationEvent.integration_id.in_(integration_ids),
                    IntegrationEvent.event_type.in_([
                        IntegrationEventType.pull_request.value,
                        IntegrationEventType.pull_request_merge.value,
                    ]),
                    IntegrationEvent.created_at >= cutoff,
                )
            )
            .order_by(IntegrationEvent.created_at)
        )
        events = result.scalars().all()

        pr_opened: dict[str, datetime] = {}
        review_durations: list[float] = []
        for event in events:
            self._consume_pr_event(event, pr_opened, review_durations)

        summary = stats_summary(review_durations)
        return {
            "avg_review_hours": summary["avg"],
            "median_review_hours": summary["p50"],
            "p95_review_hours": summary["p95"],
            "review_count": len(review_durations),
            "open_prs": len(pr_opened),
            "summary": summary,
        }

    @staticmethod
    def _consume_push_event(
        event: IntegrationEvent,
        total_commits: list[int],
        daily: dict[str, int],
        by_author: dict[str, int],
    ) -> None:
        """Fold one push event into the commit aggregates."""
        try:
            payload = json.loads(event.payload) if event.payload else {}
        except (json.JSONDecodeError, TypeError):
            payload = {}
        commits = payload.get("commits", [])
        if not isinstance(commits, list):
            return
        total_commits.append(len(commits))
        day_key = event.created_at.strftime("%Y-%m-%d")
        daily[day_key] += len(commits)
        for c in commits:
            author = c.get("author", "")
            if isinstance(author, dict):
                author = author.get("name", "unknown")
            by_author[author or "unknown"] += 1

    async def _commit_metrics(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Measure commit frequency and contributor distribution."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        integ_result = await self.db.execute(
            select(Integration.id).where(
                and_(
                    Integration.project_id == project_id,
                    Integration.integration_type.in_(["github", "gitlab"]),
                    Integration.enabled.is_(True),
                )
            )
        )
        integration_ids = list(integ_result.scalars().all())
        if not integration_ids:
            return {"total_commits": 0, "daily": [], "by_author": {}}

        result = await self.db.execute(
            select(IntegrationEvent)
            .where(
                and_(
                    IntegrationEvent.integration_id.in_(integration_ids),
                    IntegrationEvent.event_type == IntegrationEventType.push.value,
                    IntegrationEvent.created_at >= cutoff,
                )
            )
            .order_by(IntegrationEvent.created_at)
        )
        events = result.scalars().all()

        commit_counts: list[int] = []
        daily: dict[str, int] = defaultdict(int)
        by_author: dict[str, int] = defaultdict(int)
        for event in events:
            self._consume_push_event(event, commit_counts, daily, by_author)

        total_commits = sum(commit_counts)
        daily_list = [{"date": k, "count": v} for k, v in sorted(daily.items())]

        return {
            "total_commits": total_commits,
            "avg_daily_commits": round(total_commits / days, 1) if days > 0 else 0,
            "daily": daily_list,
            "by_author": dict(sorted(by_author.items(), key=lambda x: -x[1])),
            "unique_contributors": len(by_author),
        }

    async def _pr_throughput(
        self, project_id: uuid.UUID, days: int
    ) -> dict[str, Any]:
        """Count PRs opened, merged, and still open."""
        cutoff = datetime.now(UTC) - timedelta(days=days)

        integ_stmt = select(Integration.id).where(
            and_(
                Integration.project_id == project_id,
                Integration.integration_type.in_(["github", "gitlab"]),
                Integration.enabled.is_(True),
            )
        )
        integ_result = await self.db.execute(integ_stmt)
        integration_ids = list(integ_result.scalars().all())

        if not integration_ids:
            return {"opened": 0, "merged": 0, "open": 0, "merge_rate_pct": 0}

        # Count opens
        open_stmt = select(func.count(IntegrationEvent.id)).where(
            and_(
                IntegrationEvent.integration_id.in_(integration_ids),
                IntegrationEvent.event_type == IntegrationEventType.pull_request.value,
                IntegrationEvent.created_at >= cutoff,
            )
        )
        opened = (await self.db.execute(open_stmt)).scalar() or 0

        # Count merges
        merge_stmt = select(func.count(IntegrationEvent.id)).where(
            and_(
                IntegrationEvent.integration_id.in_(integration_ids),
                IntegrationEvent.event_type == IntegrationEventType.pull_request_merge.value,
                IntegrationEvent.created_at >= cutoff,
            )
        )
        merged = (await self.db.execute(merge_stmt)).scalar() or 0

        merge_rate = (merged / opened * 100) if opened > 0 else 0

        return {
            "opened": opened,
            "merged": merged,
            "merge_rate_pct": round(merge_rate, 1),
        }
