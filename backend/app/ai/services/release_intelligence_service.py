"""AI service for release readiness scoring, blocker identification, and workflow optimization."""

from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class ReleaseIntelligenceService(BaseAIService):
    """AI-powered release analytics: multi-dimensional readiness scoring,
    blocker identification, risk assessment, workflow bottleneck detection,
    and automation rule recommendations."""

    async def release_readiness_score(self, release_context_json: str) -> dict:
        prompt = prompts.get("release_intelligence", "release_readiness_score", release_context=release_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def identify_release_blockers(self, release_context_json: str) -> dict:
        prompt = prompts.get("release_intelligence", "identify_blockers", release_context=release_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def release_risk_assessment(self, release_context_json: str) -> dict:
        prompt = prompts.get("release_intelligence", "release_risk_assessment", release_context=release_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def workflow_bottleneck_analysis(self, workflow_metrics_json: str) -> dict:
        prompt = prompts.get("release_intelligence", "workflow_bottleneck", metrics=workflow_metrics_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def suggest_automation_rules(
        self, patterns_json: str, existing_rules_json: str = "[]"
    ) -> dict:
        prompt = prompts.get(
            "release_intelligence", "suggest_automation",
            patterns=patterns_json,
            existing_rules=existing_rules_json,
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)
