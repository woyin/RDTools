"""AI-era delivery efficiency metrics (M06, R33).

Replaces story points / burn-down as the measure of a hybrid human-agent
team. Three deterministic indicators computed from governed history:

- **autonomy_rate**: share of agent-driven deliveries that reached ``done``
  without human code rewrites (status transitions initiated by agents or
  system only, excluding human rework transitions back to ``in_progress``).
- **first_pass_rate**: share of agent runs whose first attempt passed all
  gates (attempt_count == 1 at completion).
- **human_bottleneck_ratio**: share of elapsed delivery time spent waiting
  for human decisions (approval request → decision windows), measured on
  completed work items.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.approval import ApprovalRequest
from app.models.audit_log import AuditLog
from app.models.work_item import WorkItem, WorkItemStatus
from app.core.actor import ActorType


def _ratio(numerator: int, denominator: int) -> float:
    """Deterministic ratio with empty-set → 0.0 semantics (never NaN)."""
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def _to_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class AIEfficiencyCalculator:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def autonomy_rate(
        self, project_id: uuid.UUID, *, days: int = 90
    ) -> dict[str, Any]:
        """Agent-driven items that reached done without human rewrites."""
        since = _window_start(days)
        agent_actor = ActorType.agent.value
        system_actor = ActorType.system.value
        human_actor = ActorType.human.value

        # Items that reached done in the window.
        done_items = (
            await self.db.execute(
                select(WorkItem.id).where(
                    WorkItem.project_id == project_id,
                    WorkItem.status == WorkItemStatus.done.value,
                    WorkItem.updated_at >= since,
                )
            )
        ).scalars().all()
        total_done = len(done_items)
        if total_done == 0:
            return self._rate_payload("autonomy_rate", 0.0, 0, 0)

        autonomous = 0
        for item_id in done_items:
            transitions = (
                await self.db.execute(
                    select(AuditLog.actor_type, AuditLog.action, AuditLog.changes)
                    .where(
                        AuditLog.entity_type == "work_item",
                        AuditLog.entity_id == str(item_id),
                        AuditLog.action.in_([
                            "work_item.status_transition",
                            "work_item.update",
                        ]),
                        AuditLog.created_at >= since,
                    )
                    .order_by(AuditLog.created_at)
                )
            ).all()
            non_system_actors = [
                row[0] for row in transitions if row[0] != system_actor
            ]
            agent_initiated = any(a == agent_actor for a in non_system_actors)
            # Autonomous means EVERY non-system transition was agent-driven:
            # any human hand-on (including finishing or reworking the item)
            # disqualifies it.
            human_touched = any(a == human_actor for a in non_system_actors)
            if agent_initiated and not human_touched:
                autonomous += 1

        rate = _ratio(autonomous, total_done)
        return self._rate_payload("autonomy_rate", rate, autonomous, total_done)

    async def first_pass_rate(
        self, project_id: uuid.UUID, *, days: int = 90
    ) -> dict[str, Any]:
        """Share of completed agent runs that succeeded on attempt 1."""
        since = _window_start(days)
        rows = (
            await self.db.execute(
                select(AgentRun.attempt, AgentRun.status).where(
                    AgentRun.project_id == project_id,
                    AgentRun.status.in_([
                        AgentRunStatus.completed.value,
                        AgentRunStatus.failed.value,
                    ]),
                    AgentRun.created_at >= since,
                )
            )
        ).all()
        completed = [r for r in rows if r[1] == AgentRunStatus.completed.value]
        first_pass = [r for r in completed if (r[0] or 1) == 1]
        rate = _ratio(len(first_pass), len(completed))
        return self._rate_payload("first_pass_rate", rate, len(first_pass), len(completed))

    async def human_bottleneck_ratio(
        self, project_id: uuid.UUID, *, days: int = 90
    ) -> dict[str, Any]:
        """Share of delivery elapsed time spent waiting for human decisions."""
        since = _window_start(days)
        items = (
            await self.db.execute(
                select(WorkItem.id, WorkItem.created_at, WorkItem.updated_at).where(
                    WorkItem.project_id == project_id,
                    WorkItem.status == WorkItemStatus.done.value,
                    WorkItem.updated_at >= since,
                )
            )
        ).all()
        total_seconds = 0.0
        waiting_seconds = 0.0
        for item_id, created_at, updated_at in items:
            start = _to_utc(created_at)
            end = _to_utc(updated_at)
            if not start or not end or end <= start:
                continue
            total_seconds += (end - start).total_seconds()
            approvals = (
                await self.db.execute(
                    select(ApprovalRequest.created_at, ApprovalRequest.decided_at).where(
                        ApprovalRequest.entity_id == str(item_id),
                        ApprovalRequest.created_at >= since,
                    )
                )
            ).all()
            for requested_at, decided_at in approvals:
                req = _to_utc(requested_at)
                dec = _to_utc(decided_at)
                if req and dec and dec > req:
                    waiting_seconds += min((dec - req).total_seconds(), (end - start).total_seconds())

        ratio = _ratio(int(waiting_seconds), int(total_seconds)) if total_seconds else 0.0
        return {
            "metric": "human_bottleneck_ratio",
            "value": round(ratio, 4),
            "waiting_seconds": int(waiting_seconds),
            "total_seconds": int(total_seconds),
            "sample_size": len(items),
            "window_days": days,
        }

    @staticmethod
    def _rate_payload(metric: str, value: float, numerator: int, denominator: int) -> dict:
        return {
            "metric": metric,
            "value": round(value, 4),
            "numerator": numerator,
            "denominator": denominator,
        }

    async def summary(self, project_id: uuid.UUID, *, days: int = 90) -> dict:
        autonomy = await self.autonomy_rate(project_id, days=days)
        first_pass = await self.first_pass_rate(project_id, days=days)
        bottleneck = await self.human_bottleneck_ratio(project_id, days=days)
        return {
            "project_id": str(project_id),
            "window_days": days,
            "autonomy_rate": autonomy,
            "first_pass_rate": first_pass,
            "human_bottleneck_ratio": bottleneck,
        }


def _window_start(days: int) -> datetime:
    from datetime import timedelta

    return datetime.now(timezone.utc) - timedelta(days=days)


