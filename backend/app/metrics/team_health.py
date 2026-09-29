"""Team health metrics: workload balance, collaboration index (Phase 2)."""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.team import TeamMember
from app.models.work_item import WorkItem
from app.work_items.categories import statuses_in_category


class TeamHealthCalculator:
    """Calculate team health metrics."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _open_workload(self, members: list[TeamMember]) -> dict[str, int]:
        """Open work items per member via one grouped query (no N+1)."""
        workload: dict[str, int] = defaultdict(int)
        owner_ids = [member.user_id for member in members]
        if not owner_ids:
            return workload
        counts_stmt = (
            select(WorkItem.owner_id, func.count(WorkItem.id))
            .where(
                and_(
                    WorkItem.owner_id.in_(owner_ids),
                    WorkItem.status.notin_(sorted(statuses_in_category("done"))),
                )
            )
            .group_by(WorkItem.owner_id)
        )
        for owner_id, cnt in (await self.db.execute(counts_stmt)).all():
            workload[str(owner_id)] = cnt or 0
        return workload

    @staticmethod
    def _workload_balance(values: list[int], avg_workload: float) -> float:
        """Balance score from the coefficient of variation (1 = perfect)."""
        if avg_workload <= 0:
            return 1.0
        stdev = statistics.stdev(values) if len(values) > 1 else 0
        return max(0.0, 1 - (stdev / avg_workload))

    async def _collaboration_index(self, team_id: uuid.UUID) -> float:
        """Share of items with distinct owner and reporter."""
        collab_stmt = select(func.count(WorkItem.id)).where(
            and_(
                WorkItem.team_id == team_id,
                WorkItem.owner_id.is_not(None),
                WorkItem.reporter_id.is_not(None),
                WorkItem.owner_id != WorkItem.reporter_id,
            )
        )
        collab_count = (await self.db.execute(collab_stmt)).scalar() or 0
        total_items = (
            await self.db.execute(
                select(func.count(WorkItem.id)).where(WorkItem.team_id == team_id)
            )
        ).scalar() or 0
        return collab_count / total_items if total_items > 0 else 0

    async def calculate(self, team_id: uuid.UUID) -> dict[str, Any]:
        """Calculate team health: workload balance, collaboration."""
        members = list(
            (
                await self.db.execute(
                    select(TeamMember).where(TeamMember.team_id == team_id)
                )
            ).scalars().all()
        )
        if not members:
            return {"team_id": str(team_id), "error": "No members found"}

        workload = await self._open_workload(members)
        values = list(workload.values())
        avg_workload = sum(values) / len(values) if values else 0
        balance_score = self._workload_balance(values, avg_workload)

        # Identify overloaded/underloaded members.
        overloaded = sum(1 for v in values if v > avg_workload * 1.5) if avg_workload > 0 else 0
        underloaded = sum(1 for v in values if v < avg_workload * 0.5) if avg_workload > 0 else 0

        return {
            "team_id": str(team_id),
            "member_count": len(members),
            "workload_balance": round(balance_score, 2),
            "avg_work_items_per_member": round(avg_workload, 1),
            "members_with_overload": overloaded,
            "members_with_underload": underloaded,
            "collaboration_index": round(await self._collaboration_index(team_id), 2),
            "workload_by_member": dict(workload),
        }
