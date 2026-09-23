"""Capacity domain schemas (T04)."""

from __future__ import annotations

import uuid
from datetime import datetime
from pydantic import BaseModel, Field

from app.models.executor_capacity import CapacityKind


class ExecutorCapacityBase(BaseModel):
    user_id: uuid.UUID
    sprint_id: uuid.UUID | None = None
    capacity_kind: CapacityKind = CapacityKind.human

    # Human metrics
    available_hours_per_day: float | None = Field(default=None, ge=0)
    max_review_slots: int | None = Field(default=None, ge=0)

    # Agent limits
    max_concurrency: int | None = Field(default=None, ge=0)
    token_budget: int | None = Field(default=None, ge=0)
    timeout_seconds_budget: int | None = Field(default=None, ge=0)


class ExecutorCapacityUpdate(BaseModel):
    expected_revision: int | None = None
    available_hours_per_day: float | None = Field(default=None, ge=0)
    max_review_slots: int | None = Field(default=None, ge=0)
    max_concurrency: int | None = Field(default=None, ge=0)
    token_budget: int | None = Field(default=None, ge=0)
    timeout_seconds_budget: int | None = Field(default=None, ge=0)


class ExecutorCapacityResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    sprint_id: uuid.UUID | None = None
    user_id: uuid.UUID
    capacity_kind: CapacityKind
    available_hours_per_day: float | None = None
    max_review_slots: int | None = None
    max_concurrency: int | None = None
    token_budget: int | None = None
    timeout_seconds_budget: int | None = None
    revision: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
