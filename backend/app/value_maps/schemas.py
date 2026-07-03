"""Schemas for value realization map responses."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class ValueMapStage(BaseModel):
    key: str
    label: str
    description: str


class ValueMapNode(BaseModel):
    id: str
    type: Literal["outcome", "work_item"]
    title: str
    outcome: str
    stage: str
    status: str | None = None
    priority: str | None = None
    work_item_type: str | None = None
    progress: float = 0.0
    risk: str | None = None
    metrics: list[str] = Field(default_factory=list)
    personas: list[str] = Field(default_factory=list)
    due_date: date | None = None
    item_count: int = 0
    realized_count: int = 0
    at_risk_count: int = 0
    weighted_value: float = 0.0
    requirement_id: uuid.UUID | None = None
    requirement_type: str | None = None
    ba_type_counts: dict[str, int] = Field(default_factory=dict)


class ValueMapLink(BaseModel):
    id: str
    source: str
    target: str
    label: str


class ValueMapSummary(BaseModel):
    total_items: int
    realized_items: int
    validation_items: int
    at_risk_items: int
    average_progress: float
    weighted_value: float
    realization_rate: float


class ValueMapResponse(BaseModel):
    project_id: uuid.UUID
    outcome_filter: str | None = None
    stages: list[ValueMapStage]
    nodes: list[ValueMapNode]
    links: list[ValueMapLink]
    summary: ValueMapSummary
    available_outcomes: list[str]
