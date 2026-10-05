"""Tests for the refactored domain-specific AI services."""

import uuid

import pytest

from app.ai.providers.base import AIInvalidResponseError, AIProvider
from app.ai.services.base import BaseAIService, get_provider
from app.ai.services.requirement_service import RequirementAIService
from app.ai.services.testing_service import TestingAIService
from app.ai.services.project_service import ProjectAIService
from app.ai.services.mutating_service import MutatingAIService
from app.ai.services.analysis_service import AnalysisAIService
from app.ai.services.intelligence_service import IntelligenceAIService
from app.ai.service import AIService


class MockProvider(AIProvider):
    def __init__(self, response: str = '{"result": "mock"}'):
        self.response = response
        self.calls: list = []

    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


# ==================================================================
# BaseAIService Tests
# ==================================================================


class TestBaseAIService:
    def test_init_default_provider(self):
        svc = BaseAIService()
        assert svc.provider is not None
        assert svc.db is None
        assert svc.current_user is None

    def test_init_with_provider(self):
        provider = MockProvider()
        svc = BaseAIService(provider=provider)
        assert svc.provider is provider

    def test_init_with_db_and_user(self):
        svc = BaseAIService(db="mock_db", current_user="mock_user")
        assert svc.db == "mock_db"
        assert svc.current_user == "mock_user"

    def test_parse_json_valid(self):
        svc = BaseAIService()
        result = svc._parse_json('{"key": "value"}')
        assert result == {"key": "value"}

    def test_parse_json_invalid(self):
        # R6-F01: unparseable output is an explicit error, not a raw_response wrapper.
        svc = BaseAIService()
        with pytest.raises(AIInvalidResponseError) as excinfo:
            svc._parse_json("not json")
        assert excinfo.value.message

    def test_parse_json_empty(self):
        svc = BaseAIService()
        with pytest.raises(AIInvalidResponseError):
            svc._parse_json("")

    def test_ensure_db_raises(self):
        svc = BaseAIService()
        with pytest.raises(ValueError, match="Database session not available"):
            svc._ensure_db()

    def test_has_db_false(self):
        svc = BaseAIService()
        assert svc._has_db() is False

    def test_has_db_true(self):
        svc = BaseAIService(db="mock_db")
        assert svc._has_db() is True

    def test_feature_param(self):
        svc = BaseAIService(feature="test_feature")
        assert svc.feature == "test_feature"


# ==================================================================
# RequirementAIService Tests
# ==================================================================


@pytest.mark.asyncio
class TestRequirementAIService:
    async def test_clarify_requirement(self):
        svc = RequirementAIService(provider=MockProvider('{"issues": [], "score": 0.8}'))
        result = await svc.clarify_requirement("some text")
        assert result["score"] == 0.8

    async def test_split_requirement(self):
        svc = RequirementAIService(provider=MockProvider('{"sub_requirements": [{"title": "Sub1"}]}'))
        result = await svc.split_requirement("big requirement", "feature")
        assert len(result["sub_requirements"]) == 1

    async def test_brainstorm_requirement(self):
        svc = RequirementAIService(provider=MockProvider('{"ideas": [{"title": "Idea1"}]}'))
        result = await svc.brainstorm_requirement("topic")
        assert len(result["ideas"]) == 1

    async def test_parse_requirements(self):
        svc = RequirementAIService(provider=MockProvider('{"requirements": [{"title": "R1"}]}'))
        result = await svc.parse_requirements("raw text")
        assert len(result["requirements"]) == 1

    async def test_analyze_requirement(self):
        svc = RequirementAIService(provider=MockProvider('{"scores": {"completeness": 0.9}, "overall_score": 0.9}'))
        result = await svc.analyze_requirement("text", ["completeness"])
        assert result["overall_score"] == 0.9

    async def test_decompose_requirement(self):
        svc = RequirementAIService(provider=MockProvider('{"items": [{"title": "Part1"}]}'))
        result = await svc.decompose_requirement("text", "vertical")
        assert len(result["items"]) == 1

    async def test_generate_stories(self):
        svc = RequirementAIService(provider=MockProvider('{"stories": [{"title": "Story1"}]}'))
        result = await svc.generate_stories("requirement text")
        assert len(result["stories"]) == 1

    async def test_analyze_dependencies(self):
        svc = RequirementAIService(provider=MockProvider('{"dependencies": [], "critical_path": []}'))
        result = await svc.analyze_dependencies('[{"id": "1"}]')
        assert "dependencies" in result

    async def test_inherits_base(self):
        assert issubclass(RequirementAIService, BaseAIService)


# ==================================================================
# TestingAIService Tests
# ==================================================================


@pytest.mark.asyncio
class TestTestingAIService:
    async def test_generate_test_cases(self):
        svc = TestingAIService(provider=MockProvider('{"test_cases": [{"title": "TC1"}]}'))
        result = await svc.generate_test_cases("requirement")
        assert len(result["test_cases"]) == 1

    async def test_generate_test_plan(self):
        svc = TestingAIService(provider=MockProvider('{"plan": {"scope": "Full"}}'))
        result = await svc.generate_test_plan("feature")
        assert "plan" in result

    async def test_analyze_test_coverage(self):
        svc = TestingAIService(provider=MockProvider('{"coverage_score": 0.8}'))
        result = await svc.analyze_test_coverage("test data")
        assert result["coverage_score"] == 0.8

    async def test_generate_acceptance_checklist(self):
        svc = TestingAIService(provider=MockProvider('{"checklist": [{"item": "Check1"}]}'))
        result = await svc.generate_acceptance_checklist("requirement")
        assert len(result["checklist"]) == 1

    async def test_verify_acceptance(self):
        svc = TestingAIService(provider=MockProvider('{"results": [], "overall_passed": true}'))
        result = await svc.verify_acceptance("implementation", ["criteria1"])
        assert result["overall_passed"] is True

    async def test_analyze_test_failure(self):
        svc = TestingAIService(provider=MockProvider('{"root_cause": "bug", "category": "code_bug"}'))
        result = await svc.analyze_test_failure("error output", "test_name")
        assert result["category"] == "code_bug"


# ==================================================================
# ProjectAIService Tests
# ==================================================================


@pytest.mark.asyncio
class TestProjectAIService:
    async def test_suggest_schedule(self):
        svc = ProjectAIService(provider=MockProvider('{"sprint_goal": "test", "items": []}'))
        result = await svc.suggest_schedule('[]', '[]', 14)
        assert "sprint_goal" in result

    async def test_detect_risks(self):
        svc = ProjectAIService(provider=MockProvider('{"risks": [{"title": "R1"}]}'))
        result = await svc.detect_risks('{}')
        assert len(result["risks"]) == 1

    async def test_predict_completion(self):
        svc = ProjectAIService(provider=MockProvider('{"estimated_completion_date": "2026-08-01"}'))
        result = await svc.predict_completion("project data")
        assert "estimated_completion_date" in result

    async def test_retrospective(self):
        svc = ProjectAIService(provider=MockProvider('{"went_well": ["good"]}'))
        result = await svc.retrospective("sprint data")
        assert "went_well" in result

    async def test_estimate_effort(self):
        svc = ProjectAIService(provider=MockProvider('{"estimated_hours": 16}'))
        result = await svc.estimate_effort("task description")
        assert result["estimated_hours"] == 16

    async def test_plan_sprint(self):
        svc = ProjectAIService(provider=MockProvider('{"sprint_goal": "goal", "selected_items": []}'))
        result = await svc.plan_sprint('{}', "goal", 40)
        assert result["sprint_goal"] == "goal"


# ==================================================================
# MutatingAIService Tests
# ==================================================================


@pytest.mark.asyncio
class TestMutatingAIService:
    async def test_no_db_returns_error(self):
        svc = MutatingAIService()
        result = await svc.create_work_item("title", str(uuid.uuid4()))
        assert "error" in result

    async def test_assign_no_db(self):
        svc = MutatingAIService()
        result = await svc.assign_work_item(str(uuid.uuid4()), str(uuid.uuid4()))
        assert "error" in result

    async def test_update_status_no_db(self):
        svc = MutatingAIService()
        result = await svc.update_work_item_status(str(uuid.uuid4()), "done")
        assert "error" in result

    async def test_create_test_case_no_db(self):
        svc = MutatingAIService()
        result = await svc.create_test_case(str(uuid.uuid4()), "Test TC")
        assert "error" in result

    async def test_detect_duplicates_no_db(self):
        svc = MutatingAIService()
        result = await svc.detect_duplicates("text", str(uuid.uuid4()))
        assert "error" in result

    async def test_create_work_item_with_db(self, db_session, seed_user, seed_project):
        svc = MutatingAIService(db=db_session, current_user=seed_user)
        result = await svc.create_work_item("New task", str(seed_project.id))
        assert result["created"] is True

    async def test_update_status_invalid(self, db_session, seed_user):
        svc = MutatingAIService(db=db_session, current_user=seed_user)
        result = await svc.update_work_item_status(str(uuid.uuid4()), "bad_status")
        assert "error" in result


# ==================================================================
# AnalysisAIService Tests
# ==================================================================


@pytest.mark.asyncio
class TestAnalysisAIService:
    async def test_assess_release_readiness(self):
        svc = AnalysisAIService(provider=MockProvider('{"ready": true, "score": 90}'))
        result = await svc.assess_release_readiness('{}')
        assert result["ready"] is True

    async def test_review_code_change(self):
        svc = AnalysisAIService(provider=MockProvider('{"approved": true, "overall_score": 8}'))
        result = await svc.review_code_change("+ new code")
        assert result["approved"] is True

    async def test_link_code_to_requirements(self):
        svc = AnalysisAIService(provider=MockProvider('{"linked_requirements": [], "summary": "No links"}'))
        result = await svc.link_code_to_requirements("+ code", "feat: test")
        assert "linked_requirements" in result

    async def test_suggest_automation_rules(self):
        svc = AnalysisAIService(provider=MockProvider('{"suggestions": [], "summary": "ok"}'))
        result = await svc.suggest_automation_rules('{}')
        assert "suggestions" in result

    async def test_suggest_assignment(self):
        svc = AnalysisAIService(provider=MockProvider('{"recommendations": [], "best_match": "u1"}'))
        result = await svc.suggest_assignment("task", '[]')
        assert "recommendations" in result


# ==================================================================
# IntelligenceAIService Tests
# ==================================================================


@pytest.mark.asyncio
class TestIntelligenceAIService:
    async def test_extract_meeting_actions(self):
        svc = IntelligenceAIService(provider=MockProvider('{"action_items": [{"title": "Task1"}], "decisions": []}'))
        result = await svc.extract_meeting_actions("meeting notes")
        assert len(result["action_items"]) == 1

    async def test_semantic_search_empty(self):
        svc = IntelligenceAIService()
        result = await svc.semantic_search("query", [])
        assert result["results"] == []

    async def test_semantic_search_with_candidates(self):
        svc = IntelligenceAIService(provider=MockProvider('{"results": [{"index": 0, "score": 0.9, "reason": "match"}]}'))
        result = await svc.semantic_search("query", [{"title": "Item1", "description": "desc"}])
        assert len(result["results"]) == 1

    async def test_chat(self):
        svc = IntelligenceAIService(provider=MockProvider("hello"))
        result = await svc.chat([{"role": "user", "content": "hi"}])
        assert result == "hello"

    async def test_draft_release_notes(self):
        svc = IntelligenceAIService(provider=MockProvider("# Release Notes\n- Fix"))
        result = await svc.draft_release_notes("context")
        assert "Release Notes" in result


# ==================================================================
# AIService Facade Tests
# ==================================================================


@pytest.mark.asyncio
class TestAIServiceFacade:
    async def test_facade_delegates_to_sub_services(self):
        svc = AIService(provider=MockProvider('{"result": "ok"}'))
        # Verify all sub-services have the same provider
        assert svc._requirement.provider is svc._provider
        assert svc._testing.provider is svc._provider
        assert svc._project.provider is svc._provider

    async def test_provider_setter_propagates(self):
        svc = AIService()
        new_provider = MockProvider()
        svc.provider = new_provider
        assert svc._requirement.provider is new_provider
        assert svc._testing.provider is new_provider
        assert svc._project.provider is new_provider
        assert svc._mutating.provider is new_provider
        assert svc._analysis.provider is new_provider
        assert svc._intelligence.provider is new_provider

    async def test_facade_clarify(self):
        svc = AIService(provider=MockProvider('{"issues": []}'))
        result = await svc.clarify_requirement("text")
        assert "issues" in result

    async def test_facade_generate_test_cases(self):
        svc = AIService(provider=MockProvider('{"test_cases": []}'))
        result = await svc.generate_test_cases("requirement")
        assert "test_cases" in result

    async def test_facade_detect_risks(self):
        svc = AIService(provider=MockProvider('{"risks": []}'))
        result = await svc.detect_risks('{}')
        assert "risks" in result

    async def test_facade_backward_compat_clarify_work_item(self):
        svc = AIService(provider=MockProvider('{"issues": []}'))
        result = await svc.clarify_work_item("raw text")
        assert "issues" in result

    async def test_facade_backward_compat_parse_requirements(self):
        svc = AIService(provider=MockProvider('{"requirements": []}'))
        result = await svc.parse_requirements("text", "proj-1", "meeting")
        assert "requirements" in result

    async def test_facade_chat(self):
        svc = AIService(provider=MockProvider("reply"))
        result = await svc.chat([{"role": "user", "content": "hi"}])
        assert result == "reply"

    async def test_facade_all_methods_exist(self):
        svc = AIService()
        methods = [
            'clarify_requirement', 'split_requirement', 'brainstorm_requirement',
            'generate_test_cases', 'generate_test_plan', 'analyze_test_coverage',
            'suggest_schedule', 'detect_risks', 'predict_completion', 'retrospective',
            'generate_daily_report', 'generate_weekly_report', 'estimate_effort',
            'create_work_item', 'assign_work_item', 'update_work_item_status',
            'detect_duplicates', 'assess_release_readiness', 'review_code_change',
            'link_code_to_requirements', 'extract_meeting_actions', 'plan_sprint',
            'semantic_search', 'chat', 'draft_release_notes',
            'clarify_work_item',  # backward compat
            'parse_requirements', 'analyze_requirement', 'decompose_requirement',
            'generate_stories', 'analyze_dependencies',
            'generate_acceptance_checklist', 'verify_acceptance', 'generate_acceptance_report',
            'analyze_test_failure', 'suggest_assignment', 'suggest_automation_rules',
            'create_test_case',
        ]
        for method_name in methods:
            assert hasattr(svc, method_name), f"Missing method: {method_name}"
            assert callable(getattr(svc, method_name)), f"Not callable: {method_name}"


# ==================================================================
# get_provider function tests
# ==================================================================


class TestGetProvider:
    def test_get_provider_is_callable(self):
        assert callable(get_provider)

    def test_base_service_uses_get_provider(self):
        """BaseAIService should work without explicit provider."""
        svc = BaseAIService()
        assert svc.provider is not None
