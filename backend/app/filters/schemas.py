"""Filter API schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class FilterCondition(BaseModel):
    field: str
    operator: str  # eq, ne, contains, gt, lt, gte, lte, in, is_empty, is_not_empty
    value: str | int | float | list | None = None


class SavedFilterCreate(BaseModel):
    name: str
    project_id: uuid.UUID | None = None
    is_shared: bool = False
    conditions: list[FilterCondition]
    sort: dict | None = None


class SavedFilterUpdate(BaseModel):
    name: str | None = None
    is_shared: bool | None = None
    conditions: list[FilterCondition] | None = None
    sort: dict | None = None


class SavedFilterResponse(BaseModel):
    id: uuid.UUID
    name: str
    owner_id: uuid.UUID
    project_id: uuid.UUID | None = None
    is_shared: bool
    conditions: list[dict]
    sort: dict | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SearchRequest(BaseModel):
    project_id: uuid.UUID | None = None
    conditions: list[FilterCondition]
    sort: dict | None = None
    limit: int = 100


class SearchResult(BaseModel):
    total: int
    items: list[dict]
