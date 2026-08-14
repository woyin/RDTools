"""AI-powered anomaly detection for development metrics (Phase 3)."""

from __future__ import annotations

import json
import uuid
import statistics
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.metrics.cycle_time import CycleTimeCalculator
from app.metrics.throughput import ThroughputCalculator
from app.metrics.wip import WIPCalculator
from app.metrics.quality_trends import QualityTrendsCalculator


class AnomalyDetector:
    """Detect anomalies in development metrics using statistical + AI methods."""

    def __init__(self, db: AsyncSession, ai_service: AIService | None = None):
        self.db = db
        self.ai_service = ai_service

    async def detect(self, project_id: uuid.UUID) -> dict[str, Any]:
        """Run all anomaly checks and return findings."""
        cycle_time = await CycleTimeCalculator(self.db).calculate_for_project(
            project_id, days=30
        )
        throughput = await ThroughputCalculator(self.db).calculate_for_project(
            project_id, days=30
        )
        wip = await WIPCalculator(self.db).get_wip_status(project_id)
        bottlenecks = await WIPCalculator(self.db).detect_bottlenecks(project_id)
        quality = await QualityTrendsCalculator(self.db).calculate(project_id, days=30)

        anomalies: list[dict] = []
        anomalies.extend(self._cycle_time_spike(cycle_time))
        anomalies.extend(self._throughput_drop(throughput))
        anomalies.extend(self._wip_overload(wip))
        anomalies.extend(self._bottleneck_buildup(bottlenecks))
        anomalies.extend(self._defect_spike(quality))

        ai_analysis = (
            await self._ai_analyze(project_id, anomalies)
            if self.ai_service and anomalies
            else None
        )

        return {
            "project_id": str(project_id),
            "anomalies": anomalies,
            "anomaly_count": len(anomalies),
            "ai_analysis": ai_analysis,
            "checked_at": datetime.now(UTC).isoformat(),
        }

    @staticmethod
    def _cycle_time_spike(cycle_time: dict) -> list[dict]:
        """Statistical anomaly detection on cycle time daily values."""
        ct_daily = [d.get("p50") for d in cycle_time.get("daily", []) if d.get("p50")]
        if len(ct_daily) < 5:
            return []
        mean_ct = statistics.mean(ct_daily)
        stdev_ct = statistics.stdev(ct_daily) if len(ct_daily) > 1 else 0
        latest_ct = ct_daily[-1]
        if stdev_ct <= 0 or abs(latest_ct - mean_ct) <= 2 * stdev_ct:
            return []
        return [
            {
                "type": "cycle_time_spike",
                "severity": "high" if latest_ct > mean_ct else "info",
                "message": f"Cycle time 异常: 最新 {latest_ct:.1f}h, 均值 {mean_ct:.1f}h (±{stdev_ct:.1f})",
                "metric_value": latest_ct,
                "expected_range": [mean_ct - 2 * stdev_ct, mean_ct + 2 * stdev_ct],
            }
        ]

    @staticmethod
    def _throughput_drop(throughput: dict) -> list[dict]:
        if throughput.get("trend_pct", 0) >= -30:
            return []
        return [
            {
                "type": "throughput_drop",
                "severity": "medium",
                "message": f"吞吐量下降 {abs(throughput['trend_pct'])}%: 本期 {throughput['current_count']} vs 上期 {throughput['previous_count']}",
                "metric_value": throughput["current_count"],
            }
        ]

    @staticmethod
    def _wip_overload(wip: dict) -> list[dict]:
        over_limit_statuses = [
            {"status": s, **info}
            for s, info in wip.get("statuses", {}).items()
            if info.get("over_limit")
        ]
        if not over_limit_statuses:
            return []
        return [
            {
                "type": "wip_overload",
                "severity": "medium",
                "message": f"WIP 超限: {len(over_limit_statuses)} 个状态超限",
                "details": over_limit_statuses,
            }
        ]

    @staticmethod
    def _bottleneck_buildup(bottlenecks: dict) -> list[dict]:
        if bottlenecks.get("total_stuck", 0) <= 5:
            return []
        return [
            {
                "type": "bottleneck_buildup",
                "severity": "high",
                "message": f"瓶颈堆积: {bottlenecks['total_stuck']} 个工作项停滞超过 7 天",
                "details": bottlenecks["bottlenecks"][:3],
            }
        ]

    @staticmethod
    def _defect_spike(quality: dict) -> list[dict]:
        dd = quality.get("defect_density", {})
        if dd.get("trend_pct", 0) <= 50:
            return []
        return [
            {
                "type": "defect_spike",
                "severity": "high",
                "message": f"缺陷密度激增 {dd['trend_pct']}%: 本期 {dd['current_count']} vs 上期 {dd['previous_count']}",
                "metric_value": dd["current_count"],
            }
        ]

    async def _ai_analyze(
        self, project_id: uuid.UUID, anomalies: list[dict]
    ) -> dict[str, Any] | None:
        """Use LLM to analyze anomalies and provide recommendations."""
        if self.ai_service is None:
            return None
        prompt = f"""分析以下开发指标异常，给出根因分析和建议行动：

{json.dumps(anomalies, ensure_ascii=False, indent=2)}

请以 JSON 格式返回：
{{
  "root_causes": ["原因1", "原因2"],
  "recommendations": ["建议1", "建议2"],
  "priority_actions": ["最紧急的行动"]
}}"""

        try:
            result = await self.ai_service.chat(
                [{"role": "user", "content": prompt}]
            )
            if isinstance(result, str):
                return json.loads(result)
            return result
        except Exception:
            return None
