"""Sprint Pydantic schemas.

JR-M09: sprint items are pure membership of work items — title,
description, story points, status and item type are projected from the
linked work item instead of being stored on the membership row.
"""

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.sprint import SprintStatus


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
    work_item_id: uuid.UUID
    assignee_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None


class SprintItemUpdate(BaseModel):
    assignee_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None


class SprintItemResponse(BaseModel):
    id: uuid.UUID
    sprint_id: uuid.UUID
    work_item_id: uuid.UUID
    assignee_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None
    # Projected from the linked work item (JR-M09)
    item_type: str | None = None
    title: str = ""
    description: str | None = None
    status: str = "todo"
    story_points: float | None = None
    work_item_number: int | None = None
    work_item_key: str | None = None
    work_item_status: str | None = None
    work_item_owner_id: uuid.UUID | None = None
    work_item_revision: int | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
