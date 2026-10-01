"""Time log API schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, FiniteFloat

from app.models.time_log import ActivityType


class TimeLogCreate(BaseModel):
    work_item_id: uuid.UUID
    hours: FiniteFloat = Field(gt=0)
    logged_date: date
    description: str | None = None
    activity_type: ActivityType = ActivityType.development


class TimeLogUpdate(BaseModel):
    hours: FiniteFloat | None = Field(default=None, gt=0)
    logged_date: date | None = None
    description: str | None = None
    activity_type: ActivityType | None = None


class TimeLogResponse(BaseModel):
    id: uuid.UUID
    work_item_id: uuid.UUID
    user_id: uuid.UUID
    hours: float
    logged_date: date
    description: str | None = None
    activity_type: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TimeSummary(BaseModel):
    work_item_id: uuid.UUID
    total_hours: float
    entry_count: int
    by_activity: dict[str, float]
