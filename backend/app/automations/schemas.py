"""Automation schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.automation import AutomationAction, AutomationRunStatus, AutomationTrigger


class AutomationRuleCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    description: str | None = None
    trigger: AutomationTrigger
    action: AutomationAction
    condition: str | None = None
    action_config: str | None = None
    is_active: bool = True


class AutomationRuleUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    trigger: AutomationTrigger | None = None
    action: AutomationAction | None = None
    condition: str | None = None
    action_config: str | None = None
    is_active: bool | None = None


class AutomationRuleResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None = None
    trigger: AutomationTrigger
    action: AutomationAction
    condition: str | None = None
    action_config: str | None = None
    created_by_id: uuid.UUID | None = None
    version: int = 1
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AutomationRunCreate(BaseModel):
    event_payload: str | None = None


class AutomationRunResponse(BaseModel):
    id: uuid.UUID
    rule_id: uuid.UUID
    status: AutomationRunStatus
    event_payload: str | None = None
    result: str | None = None
    executed_at: datetime | None = None
    draft_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None
    source_ref: str | None = None
    source_revision: int | None = None
    rule_version: int | None = None
    error_code: str | None = None
    model_name: str | None = None
    token_usage: int | None = None
    cost_usd: str | None = None
    usage_unknown: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
