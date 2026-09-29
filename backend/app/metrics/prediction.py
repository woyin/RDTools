"""AI-powered prediction for sprint completion and delivery estimates (Phase 3)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from collections import defaultdict
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.work_item import WorkItem

# JR-M09: "done" reads from the linked work item (done/closed).
_DONE_STATUSES = ("done", "closed")
from app.metrics.cycle_time import CycleTimeCalculator
from app.metrics.throughput import ThroughputCalculator
from app.work_items.categories import statuses_in_category


class PredictionEngine:
    """Predict sprint completion and delivery dates using AI + historical data."""

    def __init__(self, db: AsyncSession, ai_service: AIService | None = None):
        self.db = db
        self.ai_service = ai_service

    async def _load_recent_completed_sprints(
        self, project_id: uuid.UUID, limit: int = 3
    ) -> list[Sprint]:
        stmt = (
            select(Sprint)
            .where(
                and_(
                    Sprint.project_id == project_id,
                    Sprint.status == SprintStatus.completed.value,
                )
            )
            .order_by(Sprint.end_date.desc())
            .limit(limit)
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def _historical_velocity(self, project_id: uuid.UUID) -> float:
        """Average completed-items count over the last few sprints."""
        past_sprints = await self._load_recent_completed_sprints(project_id)
        if not past_sprints:
            return 0
        ps_ids = [ps.id for ps in past_sprints]
        all_items = (
            await self.db.execute(
                select(SprintItem.sprint_id, WorkItem.status)
                .join(WorkItem, WorkItem.id == SprintItem.work_item_id)
                .where(SprintItem.sprint_id.in_(ps_ids))
            )
        ).all()
        done_by_sprint: dict[uuid.UUID, int] = defaultdict(int)
        for sprint_id, status in all_items:
            if status in _DONE_STATUSES:
                done_by_sprint[sprint_id] += 1
        velocities = [done_by_sprint.get(ps.id, 0) for ps in past_sprints]
        return sum(velocities) / len(velocities) if velocities else 0

    @staticmethod
    def _completion_probability(
        completed: int,
        total_items: int,
        remaining: int,
        days_remaining: int,
        historical_rate: float,
    ) -> float:
        """Probability that the sprint finishes on time, capped at 1.0."""
        if remaining <= 0 or days_remaining <= 0:
            return 1.0 if completed == total_items else 0.0
        required_rate = remaining / days_remaining  # items per day needed
        if required_rate <= 0:
            return 1.0
        return min(1.0, historical_rate / required_rate)

    @staticmethod
    def _estimated_completion_date(
        now: datetime,
        remaining: int,
        historical_rate: float,
        fallback_end_date: date | None,
    ) -> str | None:
        """Projected finish date, or the sprint end date when unpredictable."""
        if historical_rate > 0 and remaining > 0:
            days_needed = remaining / historical_rate
            return (now + timedelta(days=days_needed)).date().isoformat()
        return fallback_end_date.isoformat() if fallback_end_date else None

    async def _ai_chat_or_none(self, prompt: str) -> str | None:
        """Ask the AI service, tolerating failures and non-string replies."""
        if not self.ai_service:
            return None
        try:
            result = await self.ai_service.chat([{"role": "user", "content": prompt}])
            return result if isinstance(result, str) else json.dumps(result)
        except Exception:
            return None

    async def predict_sprint_completion(
        self, sprint_id: uuid.UUID
    ) -> dict[str, Any]:
        """Predict whether current sprint will be completed on time."""
        sprint = (
            await self.db.execute(select(Sprint).where(Sprint.id == sprint_id))
        ).scalar_one_or_none()
        if not sprint:
            return {"error": "Sprint not found"}

        items = (
            await self.db.execute(
                select(WorkItem.status)
                .join(SprintItem, SprintItem.work_item_id == WorkItem.id)
                .where(SprintItem.sprint_id == sprint_id)
            )
        ).scalars().all()

        total_items = len(items)
        completed = sum(1 for status in items if status in _DONE_STATUSES)
        remaining = total_items - completed

        now = datetime.now(UTC)
        days_remaining = 0
        if sprint.end_date:
            days_remaining = max(0, (sprint.end_date - now.date()).days)

        avg_velocity = await self._historical_velocity(sprint.project_id)

        completion_rate = completed / total_items if total_items > 0 else 0
        # Historical completion rate (items per day), used to estimate the
        # date and completion probability. Defaults to a conservative rate when
        # there is no historical velocity.
        historical_rate = avg_velocity / 14 if avg_velocity > 0 else 0.5
        probability = self._completion_probability(
            completed, total_items, remaining, days_remaining, historical_rate
        )
        estimated_date = self._estimated_completion_date(
            now, remaining, historical_rate, sprint.end_date
        )

        ai_recommendations = None
        if remaining > 0:
            prompt = f"""当前 Sprint 还剩 {remaining} 个工作项，剩余 {days_remaining} 天。
历史速度: 平均每 Sprint 完成 {avg_velocity:.0f} 个。
完成概率: {probability*100:.0f}%

请给出 2-3 条建议，帮助团队提高完成概率。用中文回答。"""
            ai_recommendations = await self._ai_chat_or_none(prompt)

        return {
            "sprint_id": str(sprint_id),
            "sprint_name": sprint.name,
            "total_items": total_items,
            "completed_items": completed,
            "remaining_items": remaining,
            "days_remaining": days_remaining,
            "completion_probability": round(probability, 2),
            "estimated_completion_date": estimated_date,
            "historical_velocity": round(avg_velocity, 1),
            "risk_factors": self._identify_risks(
                completion_rate, probability, days_remaining, remaining
            ),
            "ai_recommendations": ai_recommendations,
        }

    async def predict_project_delivery(
        self, project_id: uuid.UUID
    ) -> dict[str, Any]:
        """Predict overall project delivery timeline."""
        # Count remaining work items
        remaining_stmt = select(WorkItem).where(
            and_(
                WorkItem.project_id == project_id,
                WorkItem.status.notin_(sorted(statuses_in_category("done"))),
            )
        )
        remaining_result = await self.db.execute(remaining_stmt)
        remaining_items = remaining_result.scalars().all()

        # Historical throughput
        throughput = await ThroughputCalculator(self.db).calculate_for_project(
            project_id, days=30
        )
        weekly_throughput = throughput.get("current_count", 0) / 4.3  # approx weeks in 30 days

        # Cycle time
        cycle = await CycleTimeCalculator(self.db).calculate_for_project(
            project_id, days=30
        )
        avg_cycle_hours = cycle.get("summary", {}).get("avg", 0)

        # Estimate
        remaining_count = len(remaining_items)
        if weekly_throughput > 0:
            weeks_needed = remaining_count / weekly_throughput
            estimated_date = (
                datetime.now(UTC) + timedelta(weeks=weeks_needed)
            ).date().isoformat()
        else:
            estimated_date = None

        # AI analysis
        ai_analysis = None
        if remaining_count > 0:
            prompt = f"""项目还有 {remaining_count} 个工作项未完成。
近30天完成速度: {throughput.get('current_count', 0)} 个 (趋势: {throughput.get('trend_pct', 0)}%)。
平均周期时间: {avg_cycle_hours:.1f} 小时。
预计完成日期: {estimated_date}

请分析风险因素并给出建议。用中文回答。"""
            ai_analysis = await self._ai_chat_or_none(prompt)

        return {
            "project_id": str(project_id),
            "remaining_items": remaining_count,
            "weekly_throughput": round(weekly_throughput, 1),
            "throughput_trend_pct": throughput.get("trend_pct", 0),
            "avg_cycle_time_hours": round(avg_cycle_hours, 1),
            "estimated_completion_date": estimated_date,
            "ai_analysis": ai_analysis,
        }

    @staticmethod
    def _identify_risks(
        completion_rate: float,
        probability: float,
        days_remaining: int,
        remaining: int,
    ) -> list[str]:
        risks = []
        if probability < 0.5:
            risks.append("完成概率低于 50%，建议缩减范围或增加资源")
        if days_remaining <= 2 and remaining > 3:
            risks.append("剩余时间不足，大量工作项待完成")
        if completion_rate < 0.3 and days_remaining < 7:
            risks.append("Sprint 过半但完成率不足 30%")
        return risks
