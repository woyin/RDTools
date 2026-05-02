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
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
