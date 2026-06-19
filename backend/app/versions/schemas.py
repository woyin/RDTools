"""Version Pydantic schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class VersionCreate(BaseModel):
    name: str
    description: str | None = None
    release_date: date | None = None


class VersionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    release_date: date | None = None
    status: str | None = None


class VersionResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None = None
    release_date: date | None = None
    status: str
    released_by: uuid.UUID | None = None
    released_by_name: str | None = None
    affects_count: int = 0
    fix_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WorkItemVersionAdd(BaseModel):
    version_id: uuid.UUID
    version_type: str  # "affects" or "fix"


class WorkItemVersionResponse(BaseModel):
    id: uuid.UUID
    work_item_id: uuid.UUID
    version_id: uuid.UUID
    version_name: str | None = None
    version_type: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class VersionReleaseRequest(BaseModel):
    """Release a version: optionally close all fix-version work items."""
    auto_close_work_items: bool = False
