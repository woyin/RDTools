"""Tests for AI Pydantic schema validation."""
from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.ai.schemas import (
    AIRequest,
    AIResponse,
    AssistAction,
    AssistRequest,
    AssistResponse,
    BrainstormRequest,
    ClarifyRequest,
    CodeReviewRequest,
    CodeTraceabilityRequest,
    DecomposeRequest,
    DuplicateDetectionRequest,
    EstimateEffortRequest,
    GenerateStoriesRequest,
    GenerateTestCaseRequest,
    GenerateTestPlanRequest,
    ParseRequirementsRequest,
    PredictCompletionRequest,
    ReleaseReadinessRequest,
    RetrospectiveRequest,
    SemanticSearchRequest,
    SmartAssignmentRequest,
    SplitRequest,
    StreamRequest,
    SummarizeRequest,
    SummarizeResponse,
    SuggestScheduleRequest,
    TestFailureAnalysisRequest,
)
from app.ai.agents.schemas import AgentRunRequest, AgentRunResponse, AgentStepOut


class TestAIRequestSchemas:
    def test_ai_request_required_fields(self):
        with pytest.raises(ValidationError):
            AIRequest()

    def test_ai_request_valid(self):
        req = AIRequest(messages=[{"role": "user", "content": "hello"}])
        assert req.messages == [{"role": "user", "content": "hello"}]

    def test_ai_response(self):
        resp = AIResponse(content="response text")
        assert resp.content == "response text"

    def test_clarify_request(self):
        req = ClarifyRequest(requirement_text="need more detail")
        assert req.requirement_text == "need more detail"

    def test_split_request_default_type(self):
        req = SplitRequest(requirement_text="split me")
        assert req.requirement_type == "functional"

    def test_split_request_custom_type(self):
        req = SplitRequest(requirement_text="split me", requirement_type="technical")
        assert req.requirement_type == "technical"

    def test_brainstorm_request_default_context(self):
        req = BrainstormRequest(requirement_text="idea")
        assert req.context == ""

    def test_generate_test_case_default_type(self):
        req = GenerateTestCaseRequest(requirement_text="test me")
        assert req.test_type == "functional"

    def test_parse_requirements_optional_fields(self):
        req = ParseRequirementsRequest(raw_text="some text")
        assert req.project_id is None
        assert req.source is None

    def test_parse_requirements_with_all(self):
        req = ParseRequirementsRequest(raw_text="text", project_id="p1", source="slack")
        assert req.project_id == "p1"
        assert req.source == "slack"

    def test_decompose_default_strategy(self):
        req = DecomposeRequest()
        assert req.strategy == "horizontal"

    def test_duplicate_detection_required(self):
        with pytest.raises(ValidationError):
            DuplicateDetectionRequest()
        req = DuplicateDetectionRequest(text="dup", project_id="p1")
        assert req.text == "dup"

    def test_stream_request(self):
        req = StreamRequest(messages=[{"role": "user", "content": "hi"}])
        assert len(req.messages) == 1

    def test_code_review_default_context(self):
        req = CodeReviewRequest(diff="--- a/file.py")
        assert req.context == ""

    def test_smart_assignment_required(self):
        with pytest.raises(ValidationError):
            SmartAssignmentRequest()
        req = SmartAssignmentRequest(
            work_item_description="fix bug",
            team_members=[{"name": "Alice", "skills": ["python"]}],
        )
        assert len(req.team_members) == 1

    def test_estimate_effort_optional_fields(self):
        req = EstimateEffortRequest()
        assert req.work_item is None
        assert req.context is None

    def test_semantic_search_required(self):
        with pytest.raises(ValidationError):
            SemanticSearchRequest()
        req = SemanticSearchRequest(query="search term")
        assert req.candidates == []

    def test_summarize_request_default_max_length(self):
        req = SummarizeRequest(text="long text")
        assert req.max_length == "medium"

    def test_summarize_response(self):
        resp = SummarizeResponse(summary="short", key_points=["a", "b"])
        assert len(resp.key_points) == 2

    def test_assist_action_enum(self):
        req = AssistRequest(text="hello", action=AssistAction.improve)
        assert req.action == AssistAction.improve

    def test_assist_action_invalid(self):
        with pytest.raises(ValidationError):
            AssistRequest(text="hello", action="invalid_action")

    def test_assist_response(self):
        resp = AssistResponse(result="improved text")
        assert resp.result == "improved text"


class TestAIResponseSchemas:
    def test_agent_run_request(self):
        req = AgentRunRequest(goal="analyze requirement")
        assert req.goal == "analyze requirement"
        assert req.max_steps == 8

    def test_agent_run_request_max_steps_bounds(self):
        with pytest.raises(ValidationError):
            AgentRunRequest(goal="test", max_steps=0)
        with pytest.raises(ValidationError):
            AgentRunRequest(goal="test", max_steps=21)

    def test_agent_step_out_partial(self):
        step = AgentStepOut(index=0)
        assert step.index == 0
        assert step.thought is None

    def test_agent_step_out_full(self):
        step = AgentStepOut(
            index=1,
            thought="I need to search",
            tool="search",
            arguments={"q": "test"},
            observation="found results",
        )
        assert step.tool == "search"


if __name__ == "__main__":
    pytest.main(["-v", __file__])
