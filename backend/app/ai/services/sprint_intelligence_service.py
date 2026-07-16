"""AI service for sprint intelligence: prediction, planning, retrospective, and velocity analysis."""

from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class SprintIntelligenceService(BaseAIService):
    """AI-powered sprint analytics: completion prediction, smart planning,
    retrospective generation, velocity trends, and burndown forecasting."""

    async def predict_sprint_completion(self, sprint_context_json: str) -> dict:
        prompt = prompts.get("sprint_intelligence", "predict_sprint_completion", sprint_context=sprint_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def recommend_sprint_items(
        self, backlog_json: str, capacity_json: str = "", sprint_goal: str = ""
    ) -> dict:
        prompt = prompts.get(
            "sprint_intelligence", "recommend_sprint_items",
            backlog=backlog_json,
            capacity=capacity_json or "未提供",
            sprint_goal=sprint_goal or "由你建议",
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def generate_retrospective(self, sprint_data_json: str) -> dict:
        prompt = prompts.get("sprint_intelligence", "generate_retrospective", sprint_data=sprint_data_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def velocity_analysis(self, historical_sprints_json: str) -> dict:
        prompt = prompts.get("sprint_intelligence", "velocity_analysis", historical_sprints=historical_sprints_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def sprint_burndown_prediction(
        self, current_progress_json: str, total_points: int = 0
    ) -> dict:
        prompt = prompts.get(
            "sprint_intelligence", "sprint_burndown_prediction",
            current_progress=current_progress_json,
            total_points=total_points or 0,
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)
