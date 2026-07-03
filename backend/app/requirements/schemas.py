"""Requirement Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.requirement import (
    RequirementPriority,
    RequirementStatus,
    RequirementType,
)


class RequirementCreate(BaseModel):
    project_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    type: RequirementType = RequirementType.functional
    priority: RequirementPriority = RequirementPriority.medium
    assignee_id: uuid.UUID | None = None
    acceptance_criteria: str | None = None
    notes: str | None = None
    business_value: str | None = None
    value_outcome: str | None = None
    value_metric: str | None = None
    stakeholder: str | None = None
    sort_order: int = 0


class RequirementUpdate(BaseModel):
    work_item_id: uuid.UUID | None = None
    title: str | None = None
    description: str | None = None
    type: RequirementType | None = None
    priority: RequirementPriority | None = None
    assignee_id: uuid.UUID | None = None
    acceptance_criteria: str | None = None
    notes: str | None = None
    business_value: str | None = None
    value_outcome: str | None = None
    value_metric: str | None = None
    stakeholder: str | None = None
    sort_order: int | None = None


class RequirementStatusUpdate(BaseModel):
    status: RequirementStatus


class RequirementResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    type: RequirementType
    priority: RequirementPriority
    status: RequirementStatus
    assignee_id: uuid.UUID | None = None
    reporter_id: uuid.UUID
    acceptance_criteria: str | None = None
    notes: str | None = None
    business_value: str | None = None
    value_outcome: str | None = None
    value_metric: str | None = None
    stakeholder: str | None = None
    sort_order: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RequirementTreeResponse(RequirementResponse):
    children: list["RequirementTreeResponse"] = []

    model_config = {"from_attributes": True}
