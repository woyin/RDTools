"""AI service for natural language querying across all entity types."""

from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class NLQueryService(BaseAIService):
    """Convert natural language queries into structured filters and
    provide intelligent search, filter suggestions, and result explanations."""

    async def parse_natural_language_query(
        self, query: str, available_entities: str = ""
    ) -> dict:
        prompt = prompts.get(
            "nl_query", "parse_nl_query",
            query=query,
            available_entities=available_entities or _DEFAULT_ENTITIES,
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def suggest_filters(self, query_context: str) -> dict:
        prompt = prompts.get("nl_query", "suggest_filters", query_context=query_context)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=512,
        )
        return self._parse_json(response)

    async def explain_results(self, query: str, results_json: str) -> dict:
        prompt = prompts.get("nl_query", "explain_results", query=query, results=results_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)


_DEFAULT_ENTITIES = """
work_item: type(requirement|bug|change|task|idea|decision_follow_up|technical_debt), status(needs_triage|needs_review|ready_for_planning|in_progress|needs_validation|done|closed), priority(critical|high|medium|low), assignee, tags
requirement: type(feature|bug|enhancement|epic|story|use_case|constraint|interface), status(draft|review|approved|in_progress|done|deferred|rejected|archived), business_value, stakeholder
issue: type(bug|task|improvement|new_feature|sub_task|epic), status(open|in_progress|in_review|resolved|closed|reopened|cancelled), severity(critical|major|minor|trivial), assignee
sprint: status(planning|active|completed|cancelled), name, start_date, end_date
release: status(planning|in_progress|ready|released|cancelled), version, target_date
test_run: status(pass|fail|blocked|skipped)
"""
