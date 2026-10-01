"""TestCase Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.test_case import TestCasePriority, TestCaseStatus, TestCaseType


class TestCaseCreate(BaseModel):
    project_id: uuid.UUID
    work_item_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    preconditions: str | None = None
    steps: str | None = None
    expected_result: str | None = None
    priority: TestCasePriority = TestCasePriority.medium
    type: TestCaseType = TestCaseType.functional
    assignee_id: uuid.UUID | None = None


class TestCaseUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    preconditions: str | None = None
    steps: str | None = None
    expected_result: str | None = None
    priority: TestCasePriority | None = None
    status: TestCaseStatus | None = None
    type: TestCaseType | None = None
    assignee_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None


class TestCaseResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    work_item_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    preconditions: str | None = None
    steps: str | None = None
    expected_result: str | None = None
    priority: TestCasePriority
    status: TestCaseStatus
    type: TestCaseType
    assignee_id: uuid.UUID | None = None
    ai_generated: bool
    covered_acceptance_item_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TestCaseGenerateRequest(BaseModel):
    requirement_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    test_type: TestCaseType = TestCaseType.functional
    acceptance_item_ids: list[str] | None = Field(default=None, max_length=100)


class TestCaseDraftResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    work_item_id: uuid.UUID | None = None
    suggested_by: uuid.UUID
    test_type: str
    payload: dict
    accepted: bool | None = None
    feedback: str | None = None
    # D02 provenance/versioning; legacy rows surface "unknown" markers.
    revision: int = 1
    source_revision: int | None = None
    source_hash: str | None = None
    generation_mode: str | None = None
    generation_model: str | None = None
    prompt_version: str = "unknown"
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DraftEditItem(BaseModel):
    """One normalized entry of an edited draft."""

    item_id: str | None = None
    title: str = Field(min_length=1)
    steps: str | None = None
    expected_result: str | None = None
    covered_acceptance_item_ids: list[str] = Field(default_factory=list, max_length=100)


class DraftEditRequest(BaseModel):
    """Full replacement of a pending draft's entries at a known revision."""

    expected_revision: int = Field(ge=1)
    items: list[DraftEditItem] = Field(min_length=1)


class DraftAdoptRequest(BaseModel):
    """Optional body for adopt: selection, operation id, draft revision."""

    operation_id: str | None = Field(default=None, max_length=100)
    expected_revision: int | None = Field(default=None, ge=1)
    # D05: adopt only these draft entries (stable item ids). None/omitted
    # adopts the whole draft (legacy behavior).
    item_ids: list[str] | None = Field(default=None, min_length=1)


class DraftRejectRequest(BaseModel):
    feedback: str | None = None
    # D03: idempotency key and optimistic-concurrency guard; additive so
    # legacy bodies (feedback only) stay valid.
    operation_id: str | None = Field(default=None, max_length=100)
    expected_revision: int | None = Field(default=None, ge=1)


class DraftAdoptResponse(BaseModel):
    draft_id: uuid.UUID
    adopted_case_ids: list[uuid.UUID]
    receipt_id: uuid.UUID | None = None
    replayed: bool = False
