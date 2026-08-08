"""AI-powered prediction for sprint completion and delivery estimates (Phase 3)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from collections import defaultdict
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.models.sprint import Sprint, SprintItem, SprintItemStatus, SprintStatus
from app.models.work_item import WorkItem
from app.metrics.cycle_time import CycleTimeCalculator
from app.metrics.throughput import ThroughputCalculator


class PredictionEngine:
    """Predict sprint completion and delivery dates using AI + historical data."""

    def __init__(self, db: AsyncSession, ai_service: AIService | None = None):
        self.db = db
        self.ai_service = ai_service

    async def predict_sprint_completion(
        self, sprint_id: uuid.UUID
    ) -> dict[str, Any]:
        """Predict whether current sprint will be completed on time."""
        # Get sprint
        sprint_stmt = select(Sprint).where(Sprint.id == sprint_id)
        sprint_result = await self.db.execute(sprint_stmt)
        sprint = sprint_result.scalar_one_or_none()
        if not sprint:
            return {"error": "Sprint not found"}

        # Get sprint items
        items_stmt = select(SprintItem).where(SprintItem.sprint_id == sprint_id)
        items_result = await self.db.execute(items_stmt)
        items = items_result.scalars().all()

        total_items = len(items)
        completed = sum(
            1 for i in items
            if i.status == SprintItemStatus.done.value
        )
        remaining = total_items - completed

        # Calculate days remaining
        now = datetime.now(UTC)
        days_remaining = 0
        if sprint.end_date:
            days_remaining = max(0, (sprint.end_date - now.date()).days)

        # Historical velocity from project
        project_id = sprint.project_id
        velocity_stmt = (
            select(Sprint)
            .where(
                and_(
                    Sprint.project_id == project_id,
                    Sprint.status == SprintStatus.completed.value,
                )
            )
            .order_by(Sprint.end_date.desc())
            .limit(3)
        )
        velocity_result = await self.db.execute(velocity_stmt)
        past_sprints = velocity_result.scalars().all()

        # Avg items completed per sprint
        avg_velocity = 0
        if past_sprints:
            ps_ids = [ps.id for ps in past_sprints]
            all_items = (
                await self.db.execute(select(SprintItem).where(SprintItem.sprint_id.in_(ps_ids)))
            ).scalars().all()
            done_by_sprint: dict = defaultdict(int)
            for it in all_items:
                if it.status == SprintItemStatus.done.value:
                    done_by_sprint[it.sprint_id] += 1
            velocities = [done_by_sprint.get(ps.id, 0) for ps in past_sprints]
            avg_velocity = sum(velocities) / len(velocities) if velocities else 0

        # Simple prediction
        completion_rate = completed / total_items if total_items > 0 else 0
        # Historical completion rate (items per day), used to estimate the
        # date and completion probability. Defaults to a conservative rate when
        # there is no historical velocity.
        historical_rate = avg_velocity / 14 if avg_velocity > 0 else 0.5
        if remaining > 0 and days_remaining > 0:
            required_rate = remaining / days_remaining  # items per day needed
            probability = min(1.0, historical_rate / required_rate) if required_rate > 0 else 1.0
        else:
            probability = 1.0 if completed == total_items else 0.0

        # Estimated completion date
        if historical_rate > 0 and remaining > 0:
            days_needed = remaining / historical_rate
            estimated_date = (now + timedelta(days=days_needed)).date().isoformat()
        else:
            estimated_date = sprint.end_date.isoformat() if sprint.end_date else None

        # AI enhancement
        ai_recommendations = None
        if self.ai_service and remaining > 0:
            prompt = f"""当前 Sprint 还剩 {remaining} 个工作项，剩余 {days_remaining} 天。
历史速度: 平均每 Sprint 完成 {avg_velocity:.0f} 个。
完成概率: {probability*100:.0f}%

请给出 2-3 条建议，帮助团队提高完成概率。用中文回答。"""
            try:
                result = await self.ai_service.chat(
                    [{"role": "user", "content": prompt}]
                )
                ai_recommendations = result if isinstance(result, str) else json.dumps(result)
            except Exception:
                pass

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
                WorkItem.status.notin_(["done", "closed"]),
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
        if self.ai_service and remaining_count > 0:
            prompt = f"""项目还有 {remaining_count} 个工作项未完成。
近30天完成速度: {throughput.get('current_count', 0)} 个 (趋势: {throughput.get('trend_pct', 0)}%)。
平均周期时间: {avg_cycle_hours:.1f} 小时。
预计完成日期: {estimated_date}

请分析风险因素并给出建议。用中文回答。"""
            try:
                result = await self.ai_service.chat(
                    [{"role": "user", "content": prompt}]
                )
                ai_analysis = result if isinstance(result, str) else json.dumps(result)
            except Exception:
                pass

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
