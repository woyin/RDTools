"""Sprint Pydantic schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.sprint import SprintItemStatus, SprintItemType, SprintStatus


class SprintCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    goal: str | None = None
    start_date: date | None = None
    end_date: date | None = None


class SprintUpdate(BaseModel):
    name: str | None = None
    goal: str | None = None
    status: SprintStatus | None = None
    start_date: date | None = None
    end_date: date | None = None


class SprintResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    goal: str | None = None
    status: SprintStatus
    start_date: date | None = None
    end_date: date | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SprintItemCreate(BaseModel):
    requirement_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    item_type: SprintItemType = SprintItemType.task
    title: str
    description: str | None = None
    assignee_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None
    story_points: int | None = None


class SprintItemUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    status: SprintItemStatus | None = None
    assignee_id: uuid.UUID | None = None
    story_points: int | None = None
    work_item_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None


class SprintItemResponse(BaseModel):
    id: uuid.UUID
    sprint_id: uuid.UUID
    requirement_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None
    item_type: SprintItemType
    title: str
    description: str | None = None
    status: SprintItemStatus
    assignee_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None
    story_points: int | None = None
    # T03: projected fields from linked work item
    work_item_status: str | None = None
    work_item_owner_id: uuid.UUID | None = None
    work_item_revision: int | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
