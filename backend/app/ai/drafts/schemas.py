"""Typed AI draft schemas (D08).

Each draft kind owns a payload validator. Unknown kinds are rejected at
creation — a generic dict payload with no owner can never persist.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from typing import Literal

from app.models.ai_draft import AIDraftKind, AIDraftStatus
from app.models.work_item import WorkItemPriority, WorkItemType
from app.work_items.schemas import AcceptanceItem, ClarificationQuestion
from app.work_items.specs import ExecutableSpecCreate

# Minimal payload contracts per kind; concrete kinds extend these checks in
# their own modules as they adopt the shared base.
_KIND_SCHEMAS: dict[AIDraftKind, list[str]] = {
    AIDraftKind.intake: ["title"],
    AIDraftKind.schedule: ["items"],
    AIDraftKind.sdlc: ["requirements"],
    AIDraftKind.test_summary: ["summary"],
    AIDraftKind.defect_analysis: ["analysis"],
    AIDraftKind.requirement_refinement: ["suggestions"],
    AIDraftKind.work_item_decomposition: ["items"],
    AIDraftKind.work_item_triage: ["suggestions", "recommendations"],
    AIDraftKind.project_report: ["report_type", "metrics", "narrative"],
}


class AIDraftCreate(BaseModel):
    kind: AIDraftKind
    project_id: uuid.UUID
    payload: dict
    source_ref: str | None = Field(default=None, max_length=255)
    source_revision: int | None = None
    source_hash: str | None = None
    generation_mode: str | None = None
    generation_model: str | None = None
    prompt_version: str = "unknown"

    def validate_payload(self) -> None:
        """Strictly validate the payload against the kind's contract."""
        kind = AIDraftKind(self.kind)
        required = _KIND_SCHEMAS[kind]
        missing = [key for key in required if key not in self.payload]
        if missing:
            raise ValueError(f"payload 缺少字段: {missing}")


class AIDraftResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    status: AIDraftStatus
    payload_schema_version: int
    payload: dict
    revision: int
    source_ref: str | None = None
    source_revision: int | None = None
    source_hash: str | None = None
    generation_mode: str | None = None
    generation_model: str | None = None
    prompt_version: str
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class IntakeDraftReviewUpdate(BaseModel):
    """Complete reviewed snapshot of an intake draft."""

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    type: WorkItemType | None = None
    priority: WorkItemPriority | None = None
    intent_summary: str = Field(min_length=1, max_length=5000)
    acceptance_criteria: str | None = None
    clarification_questions: list[ClarificationQuestion] = Field(max_length=100)
    scope: list[str] = Field(max_length=100)
    non_goals: list[str] = Field(max_length=100)
    edge_cases: list[str] = Field(max_length=100)
    executable_specs: list[ExecutableSpecCreate] = Field(max_length=200)
    labels: list[str] = Field(default_factory=list, max_length=100)
    parent_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    component_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)


class AIDraftDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accept", "reject"]
    expected_revision: int = Field(ge=1)
    operation_id: str | None = Field(default=None, max_length=100)
    note: str | None = None
    selected_fields: list[str] = Field(default_factory=list, max_length=100)


class RequirementRefinementValue(BaseModel):
    value: str | list[str] | list[ClarificationQuestion] | None
    certainty: Literal["fact", "assumption", "question"]
    reason: str = Field(max_length=2000)


class RequirementRefinementUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=1)
    suggestions: dict[str, RequirementRefinementValue]
    clarification_questions: list[str] = Field(default_factory=list, max_length=100)


class DecompositionItem(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=500)
    type: WorkItemType
    description: str | None = None
    story_points: FiniteFloat | None = Field(default=None, ge=0)
    estimate_basis: str | None = Field(default=None, max_length=1000)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=100)
    depends_on: list[str] = Field(default_factory=list, max_length=100)
    reason: str | None = Field(default=None, max_length=2000)


class DecompositionReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=1)
    items: list[DecompositionItem] = Field(min_length=1, max_length=50)


class AcceptanceChecklistReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=1)
    items: list[AcceptanceItem] = Field(min_length=1, max_length=100)


class TriageReviewUpdate(BaseModel):
    """Reviewed triage choices, kept on the draft until explicit adoption."""

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=1)
    owner_id: uuid.UUID | None = None
    type: WorkItemType | None = None
    priority: WorkItemPriority | None = None
    component_id: uuid.UUID | None = None
    label_ids: list[uuid.UUID] | None = None
    parent_id: uuid.UUID | None = None


class AIDecompositionGenerateRequest(BaseModel):
    mode: Literal["children", "acceptance"] = "children"
