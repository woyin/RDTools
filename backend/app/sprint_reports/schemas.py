"""Sprint report Pydantic schemas."""

import uuid
from datetime import date

from pydantic import BaseModel, Field


class SnapshotPoint(BaseModel):
    """A single data point from a sprint snapshot."""

    date: date
    total_items: int
    completed_items: int
    total_points: int
    completed_points: int
    remaining_hours: int

    model_config = {"from_attributes": True}


class BurndownData(BaseModel):
    """Story-point remaining history and explicit sprint scope changes."""

    sprint_id: uuid.UUID
    sprint_name: str
    start_date: date | None = None
    end_date: date | None = None
    total_points: float | None = None
    ideal_line: list[dict] = Field(default_factory=list)
    actual_line: list[dict] = Field(default_factory=list)
    scope_change_line: list[dict] = Field(default_factory=list)
    history_warning: str | None = None


class BurnupData(BaseModel):
    """Burnup chart data: total scope + completed over time."""

    sprint_id: uuid.UUID
    sprint_name: str
    start_date: date | None = None
    end_date: date | None = None
    scope_line: list[dict] = Field(default_factory=list)
    completed_line: list[dict] = Field(default_factory=list)
    scope_change_line: list[dict] = Field(default_factory=list)
    history_warning: str | None = None


class VelocityDataPoint(BaseModel):
    """Velocity data for a single sprint."""

    sprint_id: uuid.UUID
    sprint_name: str
    planned_points: float | None = None
    completed_points: float | None = None
    unknown_story_points_count: int = 0
    history_available: bool = True
    history_warning: str | None = None


class VelocityData(BaseModel):
    """Velocity chart data across multiple sprints."""

    project_id: uuid.UUID
    sprints: list[VelocityDataPoint] = Field(default_factory=list)
    average_velocity: float | None = None
    history_warning: str | None = None


class CumulativeFlowDataPoint(BaseModel):
    """Real item counts and story points by lifecycle category on one date."""

    date: date
    todo: int = 0
    in_progress: int = 0
    done: int = 0
    todo_points: float = 0
    in_progress_points: float = 0
    done_points: float = 0
    item_count: int = 0
    unknown_story_points_count: int = 0


class CumulativeFlowData(BaseModel):
    """Cumulative flow chart data for a sprint."""

    sprint_id: uuid.UUID
    sprint_name: str
    data_points: list[CumulativeFlowDataPoint] = Field(default_factory=list)
    history_warning: str | None = None
