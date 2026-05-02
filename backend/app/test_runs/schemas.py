"""Test run API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.test_run import TestRunResultStatus, TestRunStatus


class TestRunCreate(BaseModel):
    project_id: uuid.UUID
    work_item_id: uuid.UUID | None = None
    name: str
    description: str | None = None
    status: TestRunStatus = TestRunStatus.planned
    sprint_id: uuid.UUID | None = None
    release_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    summary: str | None = None
    results: list["TestRunResultCreate"] = Field(default_factory=list)


class TestRunUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    status: TestRunStatus | None = None
    sprint_id: uuid.UUID | None = None
    release_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    summary: str | None = None


class TestRunResultCreate(BaseModel):
    test_case_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    status: TestRunResultStatus = TestRunResultStatus.not_run
    actual_result: str | None = None
    failure_analysis: str | None = None
    create_bug_on_failure: bool = False


class TestRunResultUpdate(BaseModel):
    status: TestRunResultStatus | None = None
    actual_result: str | None = None
    failure_analysis: str | None = None


class TestRunResultResponse(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    test_case_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    status: TestRunResultStatus
    actual_result: str | None = None
    failure_analysis: str | None = None
    bug_work_item_id: uuid.UUID | None = None
    executed_by_id: uuid.UUID | None = None
    executed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TestRunResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    work_item_id: uuid.UUID | None = None
    name: str
    description: str | None = None
    status: TestRunStatus
    sprint_id: uuid.UUID | None = None
    release_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    summary: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TestRunDetailResponse(TestRunResponse):
    results: list[TestRunResultResponse] = Field(default_factory=list)


class TestRunSummaryRequest(BaseModel):
    include_risks: bool = True
    include_recommendations: bool = True
