"""Milestone request/response schemas."""

from __future__ import annotations

import datetime as _dt
import uuid

from pydantic import BaseModel, ConfigDict

from app.models.milestone import MilestoneStatus


class MilestoneCreate(BaseModel):
    name: str
    description: str | None = None
    status: MilestoneStatus = MilestoneStatus.open
    due_date: _dt.datetime | None = None


class MilestoneUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    status: MilestoneStatus | None = None
    due_date: _dt.datetime | None = None
    completed_at: _dt.datetime | None = None


class MilestoneResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None = None
    status: MilestoneStatus
    due_date: _dt.datetime | None = None
    completed_at: _dt.datetime | None = None
    created_at: _dt.datetime
    updated_at: _dt.datetime

    model_config = ConfigDict(from_attributes=True)
