"""Release API schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.release import ReleaseItemStatus, ReleaseStatus


class ReleaseCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    version: str
    description: str | None = None
    status: ReleaseStatus = ReleaseStatus.planning
    target_date: date | None = None
    owner_id: uuid.UUID | None = None
    release_notes: str | None = None
    risk_summary: str | None = None


class ReleaseUpdate(BaseModel):
    name: str | None = None
    version: str | None = None
    description: str | None = None
    status: ReleaseStatus | None = None
    target_date: date | None = None
    released_at: datetime | None = None
    owner_id: uuid.UUID | None = None
    release_notes: str | None = None
    risk_summary: str | None = None


class ReleaseItemCreate(BaseModel):
    work_item_id: uuid.UUID | None = None
    title: str
    status: ReleaseItemStatus = ReleaseItemStatus.planned
    owner_id: uuid.UUID | None = None
    notes: str | None = None
    risk: str | None = None


class ReleaseItemUpdate(BaseModel):
    title: str | None = None
    status: ReleaseItemStatus | None = None
    owner_id: uuid.UUID | None = None
    notes: str | None = None
    risk: str | None = None


class ReleaseItemResponse(BaseModel):
    id: uuid.UUID
    release_id: uuid.UUID
    work_item_id: uuid.UUID | None = None
    title: str
    status: ReleaseItemStatus
    owner_id: uuid.UUID | None = None
    notes: str | None = None
    risk: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ReleaseNotesDraftRequest(BaseModel):
    audience: str = "内部研发团队和业务干系人"
    include_risks: bool = True
    include_test_status: bool = True
    extra_notes: str | None = None


class ReleaseNotesDraftResponse(BaseModel):
    release_id: uuid.UUID
    notes: str
    draft: str


class ReleaseResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    version: str
    description: str | None = None
    status: ReleaseStatus
    target_date: date | None = None
    released_at: datetime | None = None
    owner_id: uuid.UUID | None = None
    release_notes: str | None = None
    risk_summary: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
