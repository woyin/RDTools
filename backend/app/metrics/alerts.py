"""Alert rules and notification triggers for metric thresholds (Phase 4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification
from app.models.user import User
from app.models.team import TeamMember
from app.metrics.cycle_time import CycleTimeCalculator
from app.metrics.throughput import ThroughputCalculator
from app.metrics.wip import WIPCalculator


# Default alert thresholds
ALERT_THRESHOLDS = {
    "cycle_time_p95_hours": 72,       # alert if P95 cycle time > 3 days
    "throughput_drop_pct": 40,        # alert if throughput drops > 40%
    "stuck_items_count": 5,           # alert if > 5 items stuck > 7 days
    "wip_overlimit_count": 2,         # alert if > 2 statuses over WIP limit
}


class AlertEngine:
    """Check metric thresholds and create notifications."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def check_and_notify(
        self, project_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        """Check all alert rules for a project and notify relevant users."""
        triggered: list[dict] = []

        # 1. Cycle time alert
        ct = await CycleTimeCalculator(self.db).calculate_for_project(
            project_id, days=14
        )
        ct_p95 = ct.get("summary", {}).get("p95")
        if ct_p95 and ct_p95 > ALERT_THRESHOLDS["cycle_time_p95_hours"]:
            alert = {
                "type": "cycle_time_high",
                "severity": "warning",
                "message": f"Cycle Time P95 达到 {ct_p95:.1f}h (阈值 {ALERT_THRESHOLDS['cycle_time_p95_hours']}h)",
                "project_id": str(project_id),
            }
            triggered.append(alert)
            await self._notify_project_members(
                project_id, "⚠️ Cycle Time 告警", alert["message"]
            )

        # 2. Throughput drop alert
        tp = await ThroughputCalculator(self.db).calculate_for_project(
            project_id, days=14
        )
        if tp.get("trend_pct", 0) < -ALERT_THRESHOLDS["throughput_drop_pct"]:
            alert = {
                "type": "throughput_drop",
                "severity": "warning",
                "message": f"吞吐量下降 {abs(tp['trend_pct'])}% (阈值 {ALERT_THRESHOLDS['throughput_drop_pct']}%)",
                "project_id": str(project_id),
            }
            triggered.append(alert)
            await self._notify_project_members(
                project_id, "📉 吞吐量下降", alert["message"]
            )

        # 3. Bottleneck alert
        bottlenecks = await WIPCalculator(self.db).detect_bottlenecks(project_id)
        if bottlenecks.get("total_stuck", 0) > ALERT_THRESHOLDS["stuck_items_count"]:
            alert = {
                "type": "bottleneck_buildup",
                "severity": "critical",
                "message": f"{bottlenecks['total_stuck']} 个工作项停滞超过 7 天",
                "project_id": str(project_id),
            }
            triggered.append(alert)
            await self._notify_project_members(
                project_id, "🚨 流程瓶颈", alert["message"]
            )

        # 4. WIP overlimit alert
        wip = await WIPCalculator(self.db).get_wip_status(project_id)
        overlimit = sum(
            1 for s in wip.get("statuses", {}).values() if s.get("over_limit")
        )
        if overlimit >= ALERT_THRESHOLDS["wip_overlimit_count"]:
            alert = {
                "type": "wip_overlimit",
                "severity": "warning",
                "message": f"{overlimit} 个状态超过 WIP 限制",
                "project_id": str(project_id),
            }
            triggered.append(alert)
            await self._notify_project_members(
                project_id, "⚠️ WIP 超限", alert["message"]
            )

        return triggered

    async def _notify_project_members(
        self,
        project_id: uuid.UUID,
        title: str,
        message: str,
    ) -> None:
        """Create in-app notifications for all project members."""
        from app.models.project import ProjectMember

        stmt = select(ProjectMember.user_id).where(
            ProjectMember.project_id == project_id
        )
        result = await self.db.execute(stmt)
        user_ids = result.scalars().all()

        for user_id in user_ids:
            notif = Notification(
                user_id=user_id,
                title=title,
                message=message,
                channel="in_app",
                status="unread",
                entity_type="metric_alert",
                entity_id=str(project_id),
            )
            self.db.add(notif)

        await self.db.flush()
