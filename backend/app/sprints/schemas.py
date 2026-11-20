"""Sprint Pydantic schemas.

JR-M09: sprint items are pure membership of work items — title,
description, story points, status and item type are projected from the
linked work item instead of being stored on the membership row.
"""

import uuid
from typing import Literal
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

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


class SprintCompleteRequest(BaseModel):
    """JR-U04: finish an active sprint and settle unfinished items."""

    move_unfinished: Literal["backlog", "next_sprint"]
    next_sprint_id: uuid.UUID | None = None


class SprintCompleteResponse(BaseModel):
    completed_items: int
    unfinished_items: int
    moved_items: int
    snapshot_date: date


class SprintItemCreate(BaseModel):
    work_item_id: uuid.UUID
    assignee_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None


class SprintItemUpdate(BaseModel):
    assignee_id: uuid.UUID | None = None
    reviewer_id: uuid.UUID | None = None


class ScheduleSuggestionAssignmentApply(BaseModel):
    """One reviewed assignment the human kept selected (§4.5).

    Extra keys a client still sends (title, item_type) are ignored: sprint
    items project those from the work item, so they cannot change anything.
    """

    model_config = ConfigDict(extra="ignore")

    item_id: uuid.UUID
    assignee_id: uuid.UUID | None = None
    replace_existing: bool = False


class ScheduleSuggestionApplyRequest(BaseModel):
    """The atomic apply body: one required operation id, 1..100 entries."""

    model_config = ConfigDict(extra="ignore")

    operation_id: str = Field(min_length=1, max_length=100)
    assignments: list[ScheduleSuggestionAssignmentApply] = Field(
        min_length=1, max_length=100
    )


class SprintItemResponse(BaseModel):
    id: uuid.UUID
    # JR-U04: linked work item's backlog rank (client-side ordering).
    work_item_rank: str | None = None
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
