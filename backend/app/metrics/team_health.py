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


class TeamHealthCalculator:
    """Calculate team health metrics."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate(self, team_id: uuid.UUID) -> dict[str, Any]:
        """Calculate team health: workload balance, collaboration."""
        # Get team members
        members_stmt = select(TeamMember).where(TeamMember.team_id == team_id)
        members_result = await self.db.execute(members_stmt)
        members = members_result.scalars().all()

        if not members:
            return {"team_id": str(team_id), "error": "No members found"}

        # Count open work items per member
        workload: dict[str, int] = defaultdict(int)
        # Batch-load open work item counts per owner in a single grouped query
        # instead of one SELECT per team member (avoids an N+1 for large teams).
        owner_ids = [member.user_id for member in members]
        if owner_ids:
            counts_stmt = (
                select(WorkItem.owner_id, func.count(WorkItem.id))
                .where(
                    and_(
                        WorkItem.owner_id.in_(owner_ids),
                        WorkItem.status.notin_(["done", "closed"]),
                    )
                )
                .group_by(WorkItem.owner_id)
            )
            for owner_id, cnt in (await self.db.execute(counts_stmt)).all():
                workload[str(owner_id)] = cnt or 0

        values = list(workload.values())
        avg_workload = sum(values) / len(values) if values else 0

        # Workload balance: coefficient of variation (lower = more balanced)
        if avg_workload > 0:
            stdev = statistics.stdev(values) if len(values) > 1 else 0
            cv = stdev / avg_workload  # coefficient of variation
            balance_score = max(0, 1 - cv)  # 1 = perfectly balanced
        else:
            balance_score = 1.0

        # Identify overloaded/underloaded
        overloaded = sum(1 for v in values if v > avg_workload * 1.5) if avg_workload > 0 else 0
        underloaded = sum(1 for v in values if v < avg_workload * 0.5) if avg_workload > 0 else 0

        # Collaboration: work items with multiple participants (owner + reporter different)
        collab_stmt = select(func.count(WorkItem.id)).where(
            and_(
                WorkItem.team_id == team_id,
                WorkItem.owner_id.is_not(None),
                WorkItem.reporter_id.is_not(None),
                WorkItem.owner_id != WorkItem.reporter_id,
            )
        )
        collab_result = await self.db.execute(collab_stmt)
        collab_count = collab_result.scalar() or 0

        total_items_stmt = select(func.count(WorkItem.id)).where(WorkItem.team_id == team_id)
        total_result = await self.db.execute(total_items_stmt)
        total_items = total_result.scalar() or 0

        collab_index = collab_count / total_items if total_items > 0 else 0

        return {
            "team_id": str(team_id),
            "member_count": len(members),
            "workload_balance": round(balance_score, 2),
            "avg_work_items_per_member": round(avg_workload, 1),
            "members_with_overload": overloaded,
            "members_with_underload": underloaded,
            "collaboration_index": round(collab_index, 2),
            "workload_by_member": dict(workload),
        }
