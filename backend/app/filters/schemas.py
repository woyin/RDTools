"""Filter API schemas."""

import json
import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator


def _deserialize_json(v: Any) -> Any:
    """Automatically deserialize JSON strings to Python objects."""
    if isinstance(v, str):
        try:
            return json.loads(v)
        except (json.JSONDecodeError, ValueError):
            return v
    return v


JsonList = Annotated[list, BeforeValidator(_deserialize_json)]
JsonDict = Annotated[dict | None, BeforeValidator(_deserialize_json)]


class FilterCondition(BaseModel):
    field: str
    operator: str  # eq, ne, contains, gt, lt, gte, lte, in, is_empty, is_not_empty
    value: str | int | float | list | None = None


class SavedFilterCreate(BaseModel):
    """JR-U06: ``rql`` is the primary representation; ``conditions`` is the
    legacy form kept for backward compatibility (converted on save)."""

    name: str
    project_id: uuid.UUID | None = None
    is_shared: bool = False
    favorite: bool = False
    rql: str | None = None
    conditions: list[FilterCondition] | None = None
    sort: dict | None = None


class SavedFilterUpdate(BaseModel):
    name: str | None = None
    is_shared: bool | None = None
    favorite: bool | None = None
    rql: str | None = None
    conditions: list[FilterCondition] | None = None
    sort: dict | None = None


class SavedFilterResponse(BaseModel):
    id: uuid.UUID
    name: str
    owner_id: uuid.UUID
    project_id: uuid.UUID | None = None
    is_shared: bool
    favorite: bool = False
    rql: str | None = None
    conditions: JsonList
    sort: JsonDict = None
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
