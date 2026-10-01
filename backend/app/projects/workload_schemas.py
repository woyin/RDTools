"""Project people-load responses."""

from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel


class MemberWorkload(BaseModel):
    user_id: uuid.UUID
    user_name: str
    capacity_share: float | None
    capacity_hours: float | None
    planned_hours: float
    story_points: float
    overloaded: bool | None
    load_complete: bool
    visibility_complete: bool
    unknown_estimate_count: int
    unplanned_work_item_count: int
    overdue_work_item_count: int
    review_slots_used: int
    review_slots_capacity: int | None
    review_slots_unplanned_count: int


class ProjectWorkloadResponse(BaseModel):
    project_id: uuid.UUID
    date_from: date
    date_to: date
    as_of: date
    working_days: list[int]
    visibility_complete: bool
    unassigned_work_item_count: int
    agent_work_item_count: int
    members: list[MemberWorkload]
