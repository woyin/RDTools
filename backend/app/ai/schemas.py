"""AI Pydantic schemas."""

import enum
from typing import Any

from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Original schemas (preserved)
# ---------------------------------------------------------------------------


class AIRequest(BaseModel):
    messages: list[dict[str, str]]


class AIResponse(BaseModel):
    content: str


class AIEmbeddingStatus(BaseModel):
    available: bool
    mode: str
    model: str


class AIStatusResponse(BaseModel):
    """JR-A02: provider availability without any secret material."""

    configured: bool
    provider: str
    model: str
    api_host: str
    embedding: AIEmbeddingStatus
    stub_responses: bool


class ClarifyRequest(BaseModel):
    requirement_text: str


class SplitRequest(BaseModel):
    requirement_text: str
    requirement_type: str = "functional"


class BrainstormRequest(BaseModel):
    requirement_text: str
    context: str = ""


class GenerateTestCaseRequest(BaseModel):
    requirement_text: str
    test_type: str = "functional"


# ---------------------------------------------------------------------------
# SP2 new request schemas
# ---------------------------------------------------------------------------


class ParseRequirementsRequest(BaseModel):
    raw_text: str
    project_id: str | None = None
    source: str | None = None


class AnalyzeRequirementRequest(BaseModel):
    requirement_id: str | None = None
    analysis_types: list[str] | None = None


class DecomposeRequest(BaseModel):
    requirement_id: str | None = None
    strategy: str = "horizontal"


class GenerateStoriesRequest(BaseModel):
    requirement_id: str | None = None


class GenerateTestPlanRequest(BaseModel):
    requirement_id: str | None = None


class AnalyzeTestCoverageRequest(BaseModel):
    requirement_id: str | None = None
    test_case_ids: list[str] | None = None


class AcceptanceChecklistRequest(BaseModel):
    work_item_id: str | None = None


class VerifyAcceptanceRequest(BaseModel):
    work_item_id: str | None = None
    acceptance_criteria: list[str] | None = None


class AcceptanceReportRequest(BaseModel):
    work_item_id: str | None = None


class SuggestScheduleRequest(BaseModel):
    project_id: str | None = None
    sprint_id: str | None = None


class DetectRisksRequest(BaseModel):
    project_id: str | None = None


class PredictCompletionRequest(BaseModel):
    target_id: str | None = None


class RetrospectiveRequest(BaseModel):
    sprint_id: str | None = None


class DailyReportRequest(BaseModel):
    date: str | None = None


class WeeklyReportRequest(BaseModel):
    week_start: str | None = None


class AnalyzeDependenciesRequest(BaseModel):
    project_id: str | None = None


class EstimateEffortRequest(BaseModel):
    work_item: dict[str, Any] | None = None
    context: dict[str, Any] | None = None


class StreamRequest(BaseModel):
    messages: list[dict[str, str]]
    model: str | None = None

# ==================================================================
# Phase 1 & 2 Enhancement Request Models (moved from router.py)
# ==================================================================

class DuplicateDetectionRequest(BaseModel):
    text: str
    project_id: str


class ReleaseReadinessRequest(BaseModel):
    project_context: str


class SmartAssignmentRequest(BaseModel):
    work_item_description: str
    team_members: list[dict]


class TestFailureAnalysisRequest(BaseModel):
    __test__ = False
    test_output: str
    test_name: str = ""


class CodeReviewRequest(BaseModel):
    diff: str
    context: str = ""


class MeetingIntelligenceRequest(BaseModel):
    meeting_notes: str
    project_id: str | None = None
    auto_create: bool = False


class SprintPlanningRequest(BaseModel):
    project_context: str
    sprint_goal: str = ""
    capacity_hours: float = 0


class AutomationSuggestionRequest(BaseModel):
    project_context: str
    existing_rules: str = "[]"


class CodeTraceabilityRequest(BaseModel):
    diff: str
    commit_message: str = ""
    requirements: str = "[]"


class SemanticSearchRequest(BaseModel):
    query: str
    candidates: list[dict] = []


class SummarizeRequest(BaseModel):
    text: str
    max_length: str = "medium"  # short, medium, detailed


class SummarizeResponse(BaseModel):
    summary: str
    key_points: list[str]


class AssistAction(str, enum.Enum):
    improve = "improve"
    simplify = "simplify"
    translate_en = "translate_en"
    translate_zh = "translate_zh"
    generate = "generate"
    fix_grammar = "fix_grammar"
    make_formal = "make_formal"
    make_friendly = "make_friendly"


class AssistRequest(BaseModel):
    text: str
    action: AssistAction
    context: str | None = None


class AssistResponse(BaseModel):
    result: str


# ==================================================================
# Phase 3: Evolution - Insight, Sprint Intelligence, NL Query, Release Intelligence
# ==================================================================


class CrossDomainInsightRequest(BaseModel):
    project_id: str


class ProactiveRiskScanRequest(BaseModel):
    project_id: str


class ProjectHealthScoreRequest(BaseModel):
    project_id: str


class TrendAnalysisRequest(BaseModel):
    project_id: str


class PredictSprintCompletionRequest(BaseModel):
    sprint_id: str


class RecommendSprintItemsRequest(BaseModel):
    project_id: str
    sprint_goal: str = ""
    capacity_points: float = 0


class SprintRetrospectiveRequest(BaseModel):
    sprint_id: str


class VelocityAnalysisRequest(BaseModel):
    project_id: str
    sprint_count: int = 6


class SprintBurndownPredictionRequest(BaseModel):
    sprint_id: str


class NLQueryRequest(BaseModel):
    query: str
    project_id: str | None = None


class SuggestFiltersRequest(BaseModel):
    query_context: str


class ExplainResultsRequest(BaseModel):
    query: str
    results: list[dict] = []


class ReleaseReadinessScoreRequest(BaseModel):
    release_id: str


class ReleaseBlockersRequest(BaseModel):
    release_id: str


class ReleaseRiskAssessmentRequest(BaseModel):
    release_id: str


class WorkflowBottleneckRequest(BaseModel):
    project_id: str


class WorkflowAutomationRequest(BaseModel):
    project_id: str
    existing_rules: str = "[]"
