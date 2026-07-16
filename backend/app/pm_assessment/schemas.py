"""Pydantic schemas for the PM Assessment module."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Dimension
# ---------------------------------------------------------------------------

class DimensionCreate(BaseModel):
    name: str
    category: str = "delivery"
    weight: float = 1.0
    description: str | None = None
    auto_score_rule: str | None = None
    sort_order: int = 0


class DimensionUpdate(BaseModel):
    name: str | None = None
    category: str | None = None
    weight: float | None = None
    description: str | None = None
    auto_score_rule: str | None = None
    sort_order: int | None = None


class DimensionResponse(BaseModel):
    id: uuid.UUID
    template_id: uuid.UUID
    name: str
    category: str
    weight: float
    description: str | None
    auto_score_rule: str | None
    sort_order: int
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------

class TemplateCreate(BaseModel):
    name: str
    description: str | None = None
    period_type: str = "monthly"
    dimensions: list[DimensionCreate] | None = None


class TemplateUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None
    period_type: str | None = None


class TemplateResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    is_active: bool
    period_type: str
    dimensions: list[DimensionResponse] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Dimension Score
# ---------------------------------------------------------------------------

class DimensionScoreResponse(BaseModel):
    id: uuid.UUID
    record_id: uuid.UUID
    dimension_id: uuid.UUID
    dimension_name: str | None = None
    dimension_category: str | None = None
    weight: float | None = None
    score: float
    max_score: float
    auto_score: float | None = None
    manual_score: float | None = None
    evidence: str | None = None
    comment: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class ManualScoreInput(BaseModel):
    manual_score: float = Field(ge=0, le=100)
    comment: str | None = None


# ---------------------------------------------------------------------------
# Assessment Record
# ---------------------------------------------------------------------------

class RecordCreate(BaseModel):
    template_id: uuid.UUID
    project_id: uuid.UUID
    pm_user_id: uuid.UUID
    period_start: str | None = None
    period_end: str | None = None


class RecordUpdate(BaseModel):
    status: str | None = None
    comment: str | None = None
    period_start: str | None = None
    period_end: str | None = None


class RecordResponse(BaseModel):
    id: uuid.UUID
    template_id: uuid.UUID
    project_id: uuid.UUID
    pm_user_id: uuid.UUID
    status: str
    period_start: str | None
    period_end: str | None
    total_score: float | None
    max_score: float
    level: str | None
    comment: str | None
    auto_scored_at: str | None
    dimension_scores: list[DimensionScoreResponse] = []
    # Joined fields
    project_name: str | None = None
    pm_user_name: str | None = None
    template_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Auto-score request & response
# ---------------------------------------------------------------------------

class AutoScoreRequest(BaseModel):
    days: int = Field(default=30, ge=1, le=365)


class AutoScoreResponse(BaseModel):
    record_id: uuid.UUID
    total_score: float
    level: str
    dimension_scores: list[DimensionScoreResponse]
    auto_scored_at: str


# ---------------------------------------------------------------------------
# Ranking / summary
# ---------------------------------------------------------------------------

class PMRankingItem(BaseModel):
    pm_user_id: uuid.UUID
    pm_user_name: str | None = None
    avg_score: float | None = None
    project_count: int = 0
    level: str | None = None


class PMRankingResponse(BaseModel):
    period_start: str | None
    period_end: str | None
    rankings: list[PMRankingItem]


# ---------------------------------------------------------------------------
# Default template creation helper
# ---------------------------------------------------------------------------

DEFAULT_DIMENSIONS: list[dict] = [
    {
        "name": "交付准时率",
        "category": "delivery",
        "weight": 2.0,
        "auto_score_rule": "on_time_delivery",
        "sort_order": 1,
    },
    {
        "name": "需求交付率",
        "category": "delivery",
        "weight": 1.5,
        "auto_score_rule": "requirement_completion",
        "sort_order": 2,
    },
    {
        "name": "迭代速率",
        "category": "delivery",
        "weight": 1.0,
        "auto_score_rule": "velocity_trend",
        "sort_order": 3,
    },
    {
        "name": "缺陷密度",
        "category": "quality",
        "weight": 2.0,
        "auto_score_rule": "defect_density",
        "sort_order": 4,
    },
    {
        "name": "测试通过率",
        "category": "quality",
        "weight": 1.5,
        "auto_score_rule": "test_pass_rate",
        "sort_order": 5,
    },
    {
        "name": "代码审查质量",
        "category": "quality",
        "weight": 1.0,
        "auto_score_rule": "code_review_quality",
        "sort_order": 6,
    },
    {
        "name": "流程合规度",
        "category": "process",
        "weight": 1.0,
        "auto_score_rule": "process_compliance",
        "sort_order": 7,
    },
    {
        "name": "团队协作指数",
        "category": "team",
        "weight": 1.5,
        "auto_score_rule": "team_collaboration",
        "sort_order": 8,
    },
    {
        "name": "风险预警响应",
        "category": "risk_control",
        "weight": 1.0,
        "auto_score_rule": "risk_response",
        "sort_order": 9,
    },
    {
        "name": "创新改进",
        "category": "innovation",
        "weight": 0.5,
        "auto_score_rule": "innovation_improvement",
        "sort_order": 10,
    },
]
