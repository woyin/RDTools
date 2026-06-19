"""Project Template Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ProjectTemplateCreate(BaseModel):
    name: str
    description: str | None = None
    template_type: str = "simple"
    icon: str | None = None
    workflow_config: dict | None = None
    custom_fields_config: dict | None = None
    board_config: dict | None = None
    issue_types_config: dict | None = None


class ProjectTemplateUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    template_type: str | None = None
    icon: str | None = None
    workflow_config: dict | None = None
    custom_fields_config: dict | None = None
    board_config: dict | None = None
    issue_types_config: dict | None = None
    is_active: bool | None = None


class ProjectTemplateResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    template_type: str
    icon: str | None = None
    workflow_config: dict | None = None
    custom_fields_config: dict | None = None
    board_config: dict | None = None
    issue_types_config: dict | None = None
    is_system: bool
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
