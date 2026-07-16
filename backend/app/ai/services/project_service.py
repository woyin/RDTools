"""AI service for project management: scheduling, risks, predictions, reports."""

from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class ProjectAIService(BaseAIService):
    """Handles project management AI operations."""

    async def suggest_schedule(
        self, work_items_json: str, team_json: str = "", sprint_duration_days: int = 14
    ) -> dict:
        team_section = f"\n\n团队信息：{team_json}" if team_json else ""
        prompt = prompts.get("project", "suggest_schedule", sprint_duration=sprint_duration_days, team_section=team_section, work_items=work_items_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def detect_risks(self, project_context_json: str) -> dict:
        prompt = prompts.get("project", "detect_risks", context=project_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def predict_completion(self, text: str) -> dict:
        prompt = prompts.get("project", "predict_completion", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def retrospective(self, text: str) -> dict:
        prompt = prompts.get("project", "retrospective", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_daily_report(self, text: str) -> dict:
        prompt = prompts.get("project", "generate_daily_report", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_weekly_report(self, text: str) -> dict:
        prompt = prompts.get("project", "generate_weekly_report", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def estimate_effort(self, text: str, team_context: str = "") -> dict:
        team_context_section = f"\n\n团队上下文：{team_context}" if team_context else ""
        prompt = prompts.get("project", "estimate_effort", team_context_section=team_context_section, text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def plan_sprint(
        self, project_context_json: str, sprint_goal: str = "", capacity_hours: float = 0
    ) -> dict:
        prompt = prompts.get("project", "plan_sprint",
            project_context=project_context_json,
            sprint_goal=sprint_goal or '由你建议',
            capacity_hours=capacity_hours or '由你估算')
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)
