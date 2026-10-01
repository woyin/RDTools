"""Project management report response shapes."""

from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel

from app.projects.workload_schemas import ProjectWorkloadResponse


class DailyActualHours(BaseModel):
    logged_date: date
    hours: float
    log_count: int


class PersonActualHours(BaseModel):
    user_id: uuid.UUID
    user_name: str
    hours: float
    log_count: int


class ManagementWorkHours(BaseModel):
    original_estimate_hours: float
    remaining_estimate_hours: float
    actual_hours: float
    unestimated_original_count: int
    unestimated_remaining_count: int
    unplanned_item_count: int
    daily_actual: list[DailyActualHours]
    actual_by_person: list[PersonActualHours]


class ManagementRiskItem(BaseModel):
    work_item_id: uuid.UUID
    key: str | None = None
    title: str
    status: str
    due_date: date | None = None
    owner_name: str | None = None


class BlockedManagementItem(ManagementRiskItem):
    blocker_titles: list[str]
    restricted_blocker_count: int


class ManagementMilestone(BaseModel):
    milestone_id: uuid.UUID
    name: str
    status: str
    due_date: date | None = None
    item_count: int
    completed_item_count: int
    open_item_count: int


class ManagementDefects(BaseModel):
    total: int
    by_type: dict[str, int]
    by_severity: dict[str, int]
    by_resolution: dict[str, int]
    by_status_category: dict[str, int]
    by_priority: dict[str, int]


class ProjectManagementReport(BaseModel):
    project_id: uuid.UUID
    date_from: date
    date_to: date
    as_of: date
    visible_work_item_count: int
    visibility_complete: bool
    work_hours: ManagementWorkHours
    workload: ProjectWorkloadResponse
    overdue_items: list[ManagementRiskItem]
    blocked_items: list[BlockedManagementItem]
    milestones: list[ManagementMilestone]
    defects: ManagementDefects
    warnings: list[str]
