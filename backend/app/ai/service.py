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

from typing import TYPE_CHECKING

from app.ai.providers.base import AIProvider, AIUsageContext, bind_usage_context
from app.ai.services.base import BaseAIService, get_provider
from app.core.config import get_settings  # re-exported for backward compat
from app.ai.services.requirement_service import RequirementAIService
from app.ai.services.testing_service import TestingAIService
from app.ai.services.project_service import ProjectAIService
from app.ai.services.mutating_service import MutatingAIService
from app.ai.services.analysis_service import AnalysisAIService
from app.ai.services.intelligence_service import IntelligenceAIService
from app.ai.services.insight_service import InsightAIService
from app.ai.services.sprint_intelligence_service import SprintIntelligenceService
from app.ai.services.nl_query_service import NLQueryService
from app.ai.services.release_intelligence_service import ReleaseIntelligenceService
from app.core.observability.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.models.user import User

logger = get_logger("app.ai.service")

# Re-export for backward compatibility (patchable at this module level)
def _get_provider() -> AIProvider:
    """Resolve the configured AI provider. Patchable at app.ai.service level."""
    settings = get_settings()
    if settings.ai.stub_responses is True:
        from app.ai.providers.e2e_stub import E2EStubProvider
        return E2EStubProvider()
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
        usage_context: AIUsageContext | None = None,
    ) -> None:
        self._provider = provider or get_provider()
        super().__init__(
            provider=self._provider,
            db=db,
            current_user=current_user,
            feature=feature,
            usage_context=usage_context,
        )
        # Create domain-specific service instances
        context = self.usage_context
        self._requirement = RequirementAIService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._testing = TestingAIService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._project = ProjectAIService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._mutating = MutatingAIService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._analysis = AnalysisAIService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._intelligence = IntelligenceAIService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._insight = InsightAIService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._sprint_intel = SprintIntelligenceService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._nl_query = NLQueryService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._release_intel = ReleaseIntelligenceService(
            provider=self.provider, db=db, current_user=current_user, usage_context=context,
        )
        self._sub_services = [self._requirement, self._testing, self._project, self._mutating, self._analysis, self._intelligence, self._insight, self._sprint_intel, self._nl_query, self._release_intel]

    @property
    def provider(self) -> AIProvider:
        return self._provider

    @provider.setter
    def provider(self, value: AIProvider) -> None:
        """Set provider and propagate to all domain sub-services."""
        context = getattr(self, "usage_context", None)
        self._provider = bind_usage_context(value, context) if context else value
        for sub in getattr(self, '_sub_services', []):
            sub.provider = self._provider

    # ==================================================================
    # Requirement domain
    # ==================================================================
    async def clarify_requirement(self, text: str): return await self._requirement.clarify_requirement(text)
    async def split_requirement(self, text: str, req_type: str = "feature"): return await self._requirement.split_requirement(text, req_type)
    async def brainstorm_requirement(self, topic: str): return await self._requirement.brainstorm_requirement(topic)
    async def parse_requirements(self, text: str, project_id: str = "", source: str = "", *, before_repair=None): return await self._requirement.parse_requirements(text, project_id or source, before_repair=before_repair)
    async def analyze_requirement(self, text: str, types=None): return await self._requirement.analyze_requirement(text, types)
    async def decompose_requirement(self, text: str, strategy: str = "horizontal"): return await self._requirement.decompose_requirement(text, strategy)
    async def generate_stories(self, text: str): return await self._requirement.generate_stories(text)
    async def refine_work_item(self, snapshot: dict, *, before_repair=None): return await self._requirement.refine_work_item(snapshot, before_repair=before_repair)
    async def decompose_work_item(self, snapshot: dict, *, mode: str = "children", before_repair=None): return await self._requirement.decompose_work_item(snapshot, mode=mode, before_repair=before_repair)
    async def summarize_work_item(self, source_text: str, *, max_length: str = "medium"): return await self._requirement.summarize_work_item(source_text, max_length=max_length)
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
    async def assign_work_item(self, work_item_id: str, assignee_id: str, expected_revision: int | None = None): return await self._mutating.assign_work_item(work_item_id, assignee_id, expected_revision)
    async def update_work_item_status(self, work_item_id: str, new_status: str, expected_revision: int | None = None): return await self._mutating.update_work_item_status(work_item_id, new_status, expected_revision)
    async def create_test_case(self, project_id: str, title: str, requirement_id: str | None = None, description: str = "", steps: str = "", expected_result: str = ""):
        return await self._mutating.create_test_case(project_id, title, requirement_id, description, steps, expected_result)
    async def detect_duplicates(self, text: str, project_id: str, *, current_work_item_id: str | None = None): return await self._mutating.detect_duplicates(text, project_id, current_work_item_id=current_work_item_id)

    # ==================================================================
    # Analysis domain
    # ==================================================================
    async def assess_release_readiness(self, ctx_json: str): return await self._analysis.assess_release_readiness(ctx_json)
    async def suggest_assignment(self, desc: str, team_json: str): return await self._analysis.suggest_assignment(desc, team_json)
    async def suggest_triage(self, desc: str, team_json: str, components_json: str = "[]", labels_json: str = "[]", parents_json: str = "[]"):
        return await self._analysis.suggest_triage(desc, team_json, components_json, labels_json, parents_json)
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
    # Cross-domain insight domain
    # ==================================================================
    async def cross_domain_insight(self, ctx_json: str): return await self._insight.cross_domain_insight(ctx_json)
    async def proactive_risk_scan(self, metrics_json: str): return await self._insight.proactive_risk_scan(metrics_json)
    async def project_health_score(self, ctx_json: str): return await self._insight.project_health_score(ctx_json)
    async def trend_analysis(self, data_json: str): return await self._insight.trend_analysis(data_json)

    # ==================================================================
    # Sprint intelligence domain
    # ==================================================================
    async def predict_sprint_completion(self, ctx_json: str): return await self._sprint_intel.predict_sprint_completion(ctx_json)
    async def recommend_sprint_items(self, backlog_json: str, capacity_json: str = "", sprint_goal: str = ""): return await self._sprint_intel.recommend_sprint_items(backlog_json, capacity_json, sprint_goal)
    async def generate_sprint_retrospective(self, data_json: str): return await self._sprint_intel.generate_retrospective(data_json)
    async def velocity_analysis(self, sprints_json: str): return await self._sprint_intel.velocity_analysis(sprints_json)
    async def sprint_burndown_prediction(self, progress_json: str, total_points: int = 0): return await self._sprint_intel.sprint_burndown_prediction(progress_json, total_points)

    # ==================================================================
    # Natural language query domain
    # ==================================================================
    async def parse_nl_query(self, query: str, entities: str = ""): return await self._nl_query.parse_natural_language_query(query, entities)
    async def suggest_filters(self, ctx: str): return await self._nl_query.suggest_filters(ctx)
    async def explain_search_results(self, query: str, results_json: str): return await self._nl_query.explain_results(query, results_json)

    # ==================================================================
    # Release intelligence domain
    # ==================================================================
    async def release_readiness_score(self, ctx_json: str): return await self._release_intel.release_readiness_score(ctx_json)
    async def identify_release_blockers(self, ctx_json: str): return await self._release_intel.identify_release_blockers(ctx_json)
    async def release_risk_assessment(self, ctx_json: str): return await self._release_intel.release_risk_assessment(ctx_json)
    async def workflow_bottleneck_analysis(self, metrics_json: str): return await self._release_intel.workflow_bottleneck_analysis(metrics_json)
    async def suggest_workflow_automation(self, patterns_json: str, rules_json: str = "[]"): return await self._release_intel.suggest_automation_rules(patterns_json, rules_json)


    # ==================================================================
    # Backward compatibility aliases
    # ==================================================================
    async def clarify_work_item(self, raw_text: str) -> dict:
        """Alias for clarify_requirement (backward compat)."""
        return await self.clarify_requirement(raw_text)


def get_ai_service() -> AIService:
    """Factory for AIService with default provider."""
    return AIService()
