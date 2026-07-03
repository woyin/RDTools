"""Schemas for AI SDLC orchestration."""

import uuid
from pydantic import BaseModel, Field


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
