"""Schemas for AI SDLC orchestration."""

from __future__ import annotations

import uuid
from pydantic import BaseModel, Field

VALID_REQUIREMENT_TYPES = frozenset({
    "business",
    "stakeholder",
    "solution_functional",
    "solution_non_functional",
    "transition",
})

VALID_TEST_CASE_TYPES = frozenset({
    "functional",
    "integration",
    "performance",
    "security",
    "unit",
})


class AISDLCRequest(BaseModel):
    project_id: uuid.UUID
    raw_text: str = Field(min_length=1, max_length=8000)


class AISDLCRequirementDraft(BaseModel):
    title: str
    description: str
    type: str
    priority: str = "medium"
    parent_index: int | None = None
    business_value: str
    value_outcome: str
    value_metric: str
    stakeholder: str
    acceptance_criteria: str


class AISDLCTestCaseDraft(BaseModel):
    title: str
    description: str
    steps: str
    expected_result: str
    priority: str = "medium"
    type: str = "functional"
    requirement_index: int = 2


class AISDLCPlanResponse(BaseModel):
    project_id: uuid.UUID
    raw_text: str
    value_outcome: str
    value_metric: str
    stakeholder: str
    business_value: str
    requirements: list[AISDLCRequirementDraft]
    test_cases: list[AISDLCTestCaseDraft]
    created: bool = False
    created_requirement_ids: list[uuid.UUID] = []
    created_work_item_ids: list[uuid.UUID] = []
    created_test_case_ids: list[uuid.UUID] = []
    draft_id: uuid.UUID | None = None
    revision: int | None = None
    generation_mode: str | None = None


# ---------------------------------------------------------------------------
# D14: Persistent and editable SDLC drafts
# ---------------------------------------------------------------------------


class SDLCRequirementDraftItem(BaseModel):
    item_id: str
    title: str
    description: str = ""
    type: str = "solution_functional"
    priority: str = "medium"
    parent_item_id: str | None = None
    business_value: str = ""
    value_outcome: str = ""
    value_metric: str = ""
    stakeholder: str = ""
    acceptance_criteria: str = ""


class SDLCTestCaseDraftItem(BaseModel):
    item_id: str
    title: str
    description: str = ""
    steps: str = ""
    expected_result: str = ""
    priority: str = "medium"
    type: str = "functional"
    requirement_item_id: str


class SDLCPersistentDraftCreate(BaseModel):
    project_id: uuid.UUID
    raw_text: str = Field(min_length=1, max_length=8000)


class SDLCPersistentDraftUpdate(BaseModel):
    expected_revision: int
    requirements: list[SDLCRequirementDraftItem]
    test_cases: list[SDLCTestCaseDraftItem]
    value_outcome: str | None = None
    value_metric: str | None = None
    stakeholder: str | None = None
    business_value: str | None = None


class SDLCPersistentDraftResponse(BaseModel):
    draft_id: uuid.UUID
    project_id: uuid.UUID
    kind: str = "sdlc"
    status: str
    revision: int
    generation_mode: str
    generation_model: str | None = None
    raw_text: str
    value_outcome: str
    value_metric: str
    stakeholder: str
    business_value: str
    requirements: list[SDLCRequirementDraftItem]
    test_cases: list[SDLCTestCaseDraftItem]
    created_at: str | None = None
    updated_at: str | None = None


# ---------------------------------------------------------------------------
# D15: Adoption schemas
# ---------------------------------------------------------------------------


class SDLCDraftAdoptResponse(BaseModel):
    draft_id: uuid.UUID
    receipt_id: uuid.UUID | None = None
    replayed: bool = False
    decision: str = "accepted"
    created_work_item_ids: list[uuid.UUID] = []
    created_requirement_ids: list[uuid.UUID] = []
    created_test_case_ids: list[uuid.UUID] = []


