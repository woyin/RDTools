"""Component Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ComponentCreate(BaseModel):
    name: str
    description: str | None = None
    lead_id: uuid.UUID | None = None


class ComponentUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    lead_id: uuid.UUID | None = None


class ComponentResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None = None
    lead_id: uuid.UUID | None = None
    lead_name: str | None = None
    work_item_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WorkItemComponentAdd(BaseModel):
    component_id: uuid.UUID


class WorkItemComponentResponse(BaseModel):
    id: uuid.UUID
    work_item_id: uuid.UUID
    component_id: uuid.UUID
    component_name: str | None = None

    model_config = ConfigDict(from_attributes=True)
