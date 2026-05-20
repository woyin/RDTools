"""AI Pydantic schemas."""

from typing import Any

from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Original schemas (preserved)
# ---------------------------------------------------------------------------


class AIRequest(BaseModel):
    messages: list[dict[str, str]]


class AIResponse(BaseModel):
    content: str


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
