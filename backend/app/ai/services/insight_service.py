"""AI service for cross-domain insights, proactive risk detection, and health scoring.

Correlates test failures, approval delays, blocked items, and milestone deviations
into actionable insights across all project management domains.
"""
from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class InsightAIService(BaseAIService):
    """Cross-domain AI reasoning over project management data."""

    async def cross_domain_insight(self, project_context_json: str) -> dict:
        prompt = prompts.get("insight", "cross_domain_insight", project_context=project_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def proactive_risk_scan(self, project_metrics_json: str) -> dict:
        prompt = prompts.get("insight", "proactive_risk_scan", metrics=project_metrics_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def project_health_score(self, project_context_json: str) -> dict:
        prompt = prompts.get("insight", "project_health_score", project_context=project_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def trend_analysis(self, historical_data_json: str) -> dict:
        prompt = prompts.get("insight", "trend_analysis", historical_data=historical_data_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=2048,
        )
        return self._parse_json(response)
