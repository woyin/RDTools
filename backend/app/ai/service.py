"""AI Service — facade that delegates to domain-specific services.

This module maintains backward compatibility while the actual logic lives in:
- app.ai.services.requirement_service (RequirementAIService)
- app.ai.services.testing_service (TestingAIService)
- app.ai.services.project_service (ProjectAIService)
- app.ai.services.mutating_service (MutatingAIService)
- app.ai.services.analysis_service (AnalysisAIService)
- app.ai.services.intelligence_service (IntelligenceAIService)
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from app.ai.providers.base import AIProvider
from app.ai.services.base import BaseAIService, get_provider
from app.core.config import get_settings  # re-exported for backward compat
from app.ai.services.requirement_service import RequirementAIService
from app.ai.services.testing_service import TestingAIService
from app.ai.services.project_service import ProjectAIService
from app.ai.services.mutating_service import MutatingAIService
from app.ai.services.analysis_service import AnalysisAIService
from app.ai.services.intelligence_service import IntelligenceAIService
from app.core.observability.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.models.user import User

logger = get_logger("app.ai.service")

# Re-export for backward compatibility (patchable at this module level)
def _get_provider() -> AIProvider:
    """Resolve the configured AI provider. Patchable at app.ai.service level."""
    settings = get_settings()
    provider_name = settings.ai.default_provider
    if provider_name == "openai":
        from app.ai.providers.openai_provider import OpenAIProvider
        return OpenAIProvider()
    elif provider_name == "anthropic":
        from app.ai.providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider()
    elif provider_name == "google":
        from app.ai.providers.google_provider import GoogleAIProvider
        return GoogleAIProvider()
    elif provider_name == "local":
        from app.ai.providers.local_provider import LocalProvider
        return LocalProvider()
    raise ValueError(f"Unknown AI provider: {provider_name}")
_get_provider_compat = get_provider  # backward compat alias


class AIService(BaseAIService):
    """Facade that delegates to domain-specific AI services.

    Maintains full backward compatibility — all existing callers continue
    to work unchanged. Internally, each method delegates to the appropriate
    domain service.
    """

    def __init__(
        self,
        provider: AIProvider | None = None,
        feature: str | None = None,
        db: AsyncSession | None = None,
        current_user: User | None = None,
    ) -> None:
        self._provider = provider or get_provider()
        super().__init__(provider=self._provider, db=db, current_user=current_user, feature=feature)
        # Create domain-specific service instances
        self._requirement = RequirementAIService(provider=self.provider, db=db, current_user=current_user)
        self._testing = TestingAIService(provider=self.provider, db=db, current_user=current_user)
        self._project = ProjectAIService(provider=self.provider, db=db, current_user=current_user)
        self._mutating = MutatingAIService(provider=self.provider, db=db, current_user=current_user)
        self._analysis = AnalysisAIService(provider=self.provider, db=db, current_user=current_user)
        self._intelligence = IntelligenceAIService(provider=self.provider, db=db, current_user=current_user)
        self._sub_services = [self._requirement, self._testing, self._project, self._mutating, self._analysis, self._intelligence]

    @property
    def provider(self) -> AIProvider:
        return self._provider

    @provider.setter
    def provider(self, value: AIProvider) -> None:
        """Set provider and propagate to all domain sub-services."""
        self._provider = value
        for sub in getattr(self, '_sub_services', []):
            sub.provider = value

    # ==================================================================
    # Requirement domain
    # ==================================================================
    async def clarify_requirement(self, text: str): return await self._requirement.clarify_requirement(text)
    async def split_requirement(self, text: str, req_type: str = "feature"): return await self._requirement.split_requirement(text, req_type)
    async def brainstorm_requirement(self, topic: str): return await self._requirement.brainstorm_requirement(topic)
    async def parse_requirements(self, text: str, project_id: str = "", source: str = ""): return await self._requirement.parse_requirements(text, project_id or source)
    async def analyze_requirement(self, text: str, types=None): return await self._requirement.analyze_requirement(text, types)
    async def decompose_requirement(self, text: str, strategy: str = "horizontal"): return await self._requirement.decompose_requirement(text, strategy)
    async def generate_stories(self, text: str): return await self._requirement.generate_stories(text)
    async def analyze_dependencies(self, items_json: str, desc: str = ""): return await self._requirement.analyze_dependencies(items_json, desc)

    # ==================================================================
    # Testing domain
    # ==================================================================
    async def generate_test_cases(self, text: str, test_type: str = "functional"): return await self._testing.generate_test_cases(text, test_type)
    async def generate_test_plan(self, text: str): return await self._testing.generate_test_plan(text)
    async def analyze_test_coverage(self, text: str): return await self._testing.analyze_test_coverage(text)
    async def generate_acceptance_checklist(self, text: str): return await self._testing.generate_acceptance_checklist(text)
    async def verify_acceptance(self, text: str, criteria=None): return await self._testing.verify_acceptance(text, criteria)
    async def generate_acceptance_report(self, text: str): return await self._testing.generate_acceptance_report(text)
    async def analyze_test_failure(self, output: str, name: str = ""): return await self._testing.analyze_test_failure(output, name)

    # ==================================================================
    # Project management domain
    # ==================================================================
    async def suggest_schedule(self, items_json: str, team_json: str = "", days: int = 14): return await self._project.suggest_schedule(items_json, team_json, days)
    async def detect_risks(self, ctx_json: str): return await self._project.detect_risks(ctx_json)
    async def predict_completion(self, text: str): return await self._project.predict_completion(text)
    async def retrospective(self, text: str): return await self._project.retrospective(text)
    async def generate_daily_report(self, text: str): return await self._project.generate_daily_report(text)
    async def generate_weekly_report(self, text: str): return await self._project.generate_weekly_report(text)
    async def estimate_effort(self, text: str, team_ctx: str = ""): return await self._project.estimate_effort(text, team_ctx)
    async def plan_sprint(self, project_context_json: str, sprint_goal: str = "", capacity_hours: float = 0): return await self._project.plan_sprint(project_context_json, sprint_goal, capacity_hours)

    # ==================================================================
    # Mutating domain
    # ==================================================================
    async def create_work_item(self, title: str, project_id: str, description: str = "", item_type: str = "task", priority: str = "medium"):
        return await self._mutating.create_work_item(title, project_id, description, item_type, priority)
    async def assign_work_item(self, work_item_id: str, assignee_id: str): return await self._mutating.assign_work_item(work_item_id, assignee_id)
    async def update_work_item_status(self, work_item_id: str, new_status: str): return await self._mutating.update_work_item_status(work_item_id, new_status)
    async def create_test_case(self, project_id: str, title: str, requirement_id: str | None = None, description: str = "", steps: str = "", expected_result: str = ""):
        return await self._mutating.create_test_case(project_id, title, requirement_id, description, steps, expected_result)
    async def detect_duplicates(self, text: str, project_id: str): return await self._mutating.detect_duplicates(text, project_id)

    # ==================================================================
    # Analysis domain
    # ==================================================================
    async def assess_release_readiness(self, ctx_json: str): return await self._analysis.assess_release_readiness(ctx_json)
    async def suggest_assignment(self, desc: str, team_json: str): return await self._analysis.suggest_assignment(desc, team_json)
    async def review_code_change(self, diff: str, context: str = ""): return await self._analysis.review_code_change(diff, context)
    async def link_code_to_requirements(self, diff: str, commit_message: str = "", requirements_json: str = "[]"):
        return await self._analysis.link_code_to_requirements(diff, commit_message, requirements_json)
    async def suggest_automation_rules(self, ctx_json: str, existing_json: str = "[]"): return await self._analysis.suggest_automation_rules(ctx_json, existing_json)

    # ==================================================================
    # Intelligence domain
    # ==================================================================
    async def extract_meeting_actions(self, notes: str, project_id: str | None = None): return await self._intelligence.extract_meeting_actions(notes, project_id)
    async def semantic_search(self, query: str, candidates: list[dict]): return await self._intelligence.semantic_search(query, candidates)
    async def chat(self, messages: list[dict[str, str]]): return await self._intelligence.chat(messages)
    async def draft_release_notes(self, context: str): return await self._intelligence.draft_release_notes(context)


    # ==================================================================
    # Backward compatibility aliases
    # ==================================================================
    async def clarify_work_item(self, raw_text: str) -> dict:
        """Alias for clarify_requirement (backward compat)."""
        return await self.clarify_requirement(raw_text)


def get_ai_service() -> AIService:
    """Factory for AIService with default provider."""
    return AIService()
