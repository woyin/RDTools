"""Project timeline response shapes."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class TimelineMilestoneBrief(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    due_date: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class TimelineItem(BaseModel):
    id: uuid.UUID
    key: str | None = None
    title: str
    type: str
    status: str
    status_category: str
    revision: int
    owner_id: uuid.UUID | None = None
    owner_name: str | None = None
    parent_id: uuid.UUID | None = None
    parent_key: str | None = None
    parent_title: str | None = None
    start_date: date | None = None
    due_date: date | None = None
    milestone_id: uuid.UUID | None = None
    milestone: TimelineMilestoneBrief | None = None


class TimelineDependency(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    target_id: uuid.UUID
    source_key: str | None = None
    target_key: str | None = None
    source_title: str
    target_title: str


class ProjectTimelineResponse(BaseModel):
    project_id: uuid.UUID
    items: list[TimelineItem]
    milestones: list[TimelineMilestoneBrief]
    dependencies: list[TimelineDependency]
    undated_item_count: int
