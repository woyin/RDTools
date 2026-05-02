"""Issue tracking Pydantic schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.issue import IssuePriority, IssueSeverity, IssueStatus, IssueType


class IssueCreate(BaseModel):
    project_id: uuid.UUID
    issue_type: IssueType = IssueType.task
    summary: str
    description: str | None = None
    priority: IssuePriority = IssuePriority.medium
    severity: IssueSeverity | None = None
    labels: str | None = None
    environment: str | None = None
    reproduction_steps: str | None = None
    acceptance_criteria: str | None = None
    story_points: int | None = None
    due_date: date | None = None
    requirement_id: uuid.UUID | None = None
    sprint_id: uuid.UUID | None = None
    test_case_id: uuid.UUID | None = None
    release_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None


class IssueUpdate(BaseModel):
    issue_type: IssueType | None = None
    summary: str | None = None
    description: str | None = None
    status: IssueStatus | None = None
    priority: IssuePriority | None = None
    severity: IssueSeverity | None = None
    labels: str | None = None
    environment: str | None = None
    reproduction_steps: str | None = None
    acceptance_criteria: str | None = None
    story_points: int | None = None
    due_date: date | None = None
    requirement_id: uuid.UUID | None = None
    sprint_id: uuid.UUID | None = None
    test_case_id: uuid.UUID | None = None
    release_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    ai_triage: str | None = None


class IssueStatusUpdate(BaseModel):
    status: IssueStatus


class IssueResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    issue_key: str
    issue_type: IssueType
    summary: str
    description: str | None = None
    status: IssueStatus
    priority: IssuePriority
    severity: IssueSeverity | None = None
    labels: str | None = None
    environment: str | None = None
    reproduction_steps: str | None = None
    acceptance_criteria: str | None = None
    story_points: int | None = None
    due_date: date | None = None
    ai_triage: str | None = None
    requirement_id: uuid.UUID | None = None
    sprint_id: uuid.UUID | None = None
    test_case_id: uuid.UUID | None = None
    release_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    reporter_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class IssueTriageRequest(BaseModel):
    include_fix_plan: bool = True
    include_test_plan: bool = True
