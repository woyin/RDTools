"""AI Pydantic schemas."""

import enum
import uuid
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator


# ---------------------------------------------------------------------------
# Original schemas (preserved)
# ---------------------------------------------------------------------------


class AIRequest(BaseModel):
    project_id: uuid.UUID
    work_item_id: uuid.UUID | None = None
    messages: list[dict[str, str]] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def validate_messages(self) -> "AIRequest":
        if any(message.get("role") not in {"user", "assistant"} for message in self.messages):
            raise ValueError("只接受 user / assistant 消息，system 指令由服务端管理")
        if not any(
            message.get("role") == "user" and message.get("content", "").strip()
            for message in self.messages
        ):
            raise ValueError("messages 至少要有一条用户消息")
        if any(len(message.get("content", "")) > 10_000 for message in self.messages):
            raise ValueError("单条消息不能超过 10000 个字符")
        return self


class AIWorkItemCitation(BaseModel):
    work_item_id: uuid.UUID
    key: str
    title: str


class AIResponse(BaseModel):
    content: str
    citations: list[AIWorkItemCitation] = Field(default_factory=list)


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
    project_id: uuid.UUID
    sprint_id: uuid.UUID | None = None
    capacity_story_points: FiniteFloat | None = Field(default=None, ge=0)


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


class ProjectReportDraftRequest(BaseModel):
    project_id: uuid.UUID
    report_type: Literal["daily", "weekly", "retrospective"]
    date_from: date | None = None
    date_to: date | None = None
    sprint_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_period(self) -> "ProjectReportDraftRequest":
        if self.report_type == "retrospective":
            if self.sprint_id is None:
                raise ValueError("迭代回顾必须指定 sprint_id")
            if self.date_from is not None or self.date_to is not None:
                raise ValueError("迭代回顾日期由迭代确定")
        else:
            if self.sprint_id is not None or self.date_from is None or self.date_to is None:
                raise ValueError("站会与周报必须指定日期区间，且不能指定迭代")
            if self.date_to < self.date_from:
                raise ValueError("结束日期不能早于开始日期")
            day_span = (self.date_to - self.date_from).days
            if day_span > 31:
                raise ValueError("AI 报告区间不能超过 32 天")
            if self.report_type == "daily" and day_span != 0:
                raise ValueError("站会报告必须是单日区间")
            if self.report_type == "weekly" and day_span > 6:
                raise ValueError("周报区间不能超过 7 天")
        return self


class ReportDraftTaskResponse(BaseModel):
    """Background report draft task (JR-AI08): immediate enqueue result and
    the pollable task state.

    ``attempts``/``attempt_count`` are the R8-R01 audit trail: every generation
    attempt (including the automatic repair round-trip) and why it was rejected.
    """

    task_id: uuid.UUID
    status: Literal["queued", "generating", "succeeded", "failed", "cancelled"]
    draft_id: uuid.UUID | None = None
    error_code: str | None = None
    error_detail: str | None = None
    attempt_count: int | None = None
    attempts: list[dict] = Field(default_factory=list)


class ProjectReportNarrativeEntry(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    work_item_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class ProjectReportDraftUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    expected_revision: int = Field(ge=1)
    summary: str = Field(min_length=1, max_length=5000)
    highlights: list[ProjectReportNarrativeEntry] = Field(default_factory=list, max_length=50)
    risks: list[ProjectReportNarrativeEntry] = Field(default_factory=list, max_length=50)
    next_steps: list[ProjectReportNarrativeEntry] = Field(default_factory=list, max_length=50)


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
    # R4-D02: exclude the item being edited from its own duplicate candidates.
    current_work_item_id: str | None = None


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
    work_item_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    text: str | None = Field(default=None, max_length=50_000)
    max_length: Literal["short", "medium", "detailed"] = "medium"

    @model_validator(mode="after")
    def require_source(self) -> "SummarizeRequest":
        if self.work_item_id is None and (not self.text or self.project_id is None):
            raise ValueError("summary requires a work_item_id or text with project_id")
        return self


class SummarizeResponse(BaseModel):
    summary: str
    key_points: list[str]
    cached: bool = False
    stale: bool = False
    source_revision: int | None = None
    source_hash: str | None = None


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
    project_id: uuid.UUID | None = None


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
