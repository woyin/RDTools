"""Workflow transition schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.workflow import WorkflowEntityType


class WorkflowTransitionCreate(BaseModel):
    project_id: uuid.UUID | None = None
    entity_type: WorkflowEntityType
    name: str
    from_status: str
    to_status: str
    role_required: str | None = None
    guard_description: str | None = None
    automation_hint: str | None = None
    sort_order: int = 0
    is_active: bool = True


class WorkflowTransitionUpdate(BaseModel):
    name: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    role_required: str | None = None
    guard_description: str | None = None
    automation_hint: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class WorkflowTransitionResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None = None
    entity_type: WorkflowEntityType
    name: str
    from_status: str
    to_status: str
    role_required: str | None = None
    guard_description: str | None = None
    automation_hint: str | None = None
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WorkflowTemplateRequest(BaseModel):
    project_id: uuid.UUID | None = None
    entity_type: WorkflowEntityType
