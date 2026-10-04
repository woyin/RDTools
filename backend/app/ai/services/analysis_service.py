"""AI service for code review, release readiness, traceability, and assignment."""

from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class AnalysisAIService(BaseAIService):
    """Handles analysis-related AI operations."""

    async def assess_release_readiness(self, project_context_json: str) -> dict:
        prompt = prompts.get("analysis", "assess_release_readiness", project_context=project_context_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=1024,
        )
        return self._parse_json(response)

    async def suggest_assignment(
        self, work_item_description: str, team_members_json: str
    ) -> dict:
        prompt = prompts.get("analysis", "suggest_assignment", work_item=work_item_description, team=team_members_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=2048,
            **self._structured_response_options(),
        )
        return self._parse_json(response)

    async def suggest_triage(
        self,
        work_item_description: str,
        team_members_json: str,
        components_json: str = "[]",
        labels_json: str = "[]",
        parent_candidates_json: str = "[]",
    ) -> dict:
        """Six-field triage suggestion: owner, type, priority, component, labels, parent."""
        prompt = prompts.get(
            "analysis",
            "suggest_triage",
            work_item=work_item_description,
            team=team_members_json,
            components=components_json,
            labels=labels_json,
            parents=parent_candidates_json,
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=2048,
            **self._structured_response_options(),
        )
        return self._parse_json(response)

    async def review_code_change(self, diff: str, context: str = "") -> dict:
        prompt = prompts.get("analysis", "review_code_change", context=context, diff=diff)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=2048,
        )
        return self._parse_json(response)

    async def link_code_to_requirements(
        self, diff: str, commit_message: str = "", requirements_json: str = "[]"
    ) -> dict:
        prompt = prompts.get("analysis", "link_code_to_requirements", commit_message=commit_message, diff=diff, requirements=requirements_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=2048,
        )
        return self._parse_json(response)

    async def suggest_automation_rules(
        self, project_context_json: str, existing_rules_json: str = "[]"
    ) -> dict:
        prompt = prompts.get("analysis", "suggest_automation_rules", project_context=project_context_json, existing_rules=existing_rules_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.3, max_tokens=2048,
        )
        return self._parse_json(response)
