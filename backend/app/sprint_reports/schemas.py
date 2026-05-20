"""Sprint report Pydantic schemas."""

import uuid
from datetime import date

from pydantic import BaseModel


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
    """Burndown chart data: ideal line + actual line."""

    sprint_id: uuid.UUID
    sprint_name: str
    start_date: date | None = None
    end_date: date | None = None
    total_points: int = 0
    ideal_line: list[dict] = []
    actual_line: list[dict] = []


class BurnupData(BaseModel):
    """Burnup chart data: total scope + completed over time."""

    sprint_id: uuid.UUID
    sprint_name: str
    start_date: date | None = None
    end_date: date | None = None
    scope_line: list[dict] = []
    completed_line: list[dict] = []


class VelocityDataPoint(BaseModel):
    """Velocity data for a single sprint."""

    sprint_id: uuid.UUID
    sprint_name: str
    completed_points: int


class VelocityData(BaseModel):
    """Velocity chart data across multiple sprints."""

    project_id: uuid.UUID
    sprints: list[VelocityDataPoint] = []
    average_velocity: float = 0.0


class CumulativeFlowDataPoint(BaseModel):
    """Cumulative flow data for a single day."""

    date: date
    todo: int = 0
    in_progress: int = 0
    in_review: int = 0
    done: int = 0


class CumulativeFlowData(BaseModel):
    """Cumulative flow chart data for a sprint."""

    sprint_id: uuid.UUID
    sprint_name: str
    data_points: list[CumulativeFlowDataPoint] = []
