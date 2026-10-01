"""Capacity domain schemas (T04)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from pydantic import BaseModel, Field, FiniteFloat, field_validator

from app.models.executor_capacity import CapacityKind


class ExecutorCapacityBase(BaseModel):
    user_id: uuid.UUID
    sprint_id: uuid.UUID | None = None
    expected_revision: int | None = Field(default=None, ge=1)
    capacity_kind: CapacityKind = CapacityKind.human

    # Human metrics
    available_hours_per_day: FiniteFloat | None = Field(default=None, ge=0)
    max_review_slots: int | None = Field(default=None, ge=0)
    capacity_share: FiniteFloat | None = Field(default=None, ge=0, le=1)
    unavailable_dates: list[date] = Field(default_factory=list)

    # Agent limits
    max_concurrency: int | None = Field(default=None, ge=0)
    token_budget: int | None = Field(default=None, ge=0)
    timeout_seconds_budget: int | None = Field(default=None, ge=0)

    @field_validator("unavailable_dates")
    @classmethod
    def validate_unavailable_dates(cls, value: list[date]) -> list[date]:
        if len(set(value)) != len(value):
            raise ValueError("unavailable_dates cannot contain duplicates")
        return sorted(value)


class ExecutorCapacityUpdate(BaseModel):
    expected_revision: int | None = None
    available_hours_per_day: float | None = Field(default=None, ge=0)
    max_review_slots: int | None = Field(default=None, ge=0)
    max_concurrency: int | None = Field(default=None, ge=0)
    token_budget: int | None = Field(default=None, ge=0)
    timeout_seconds_budget: int | None = Field(default=None, ge=0)
    capacity_share: FiniteFloat | None = Field(default=None, ge=0, le=1)
    unavailable_dates: list[date] | None = None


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
    capacity_share: float | None = None
    unavailable_dates: list[date] = Field(default_factory=list)
    revision: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
