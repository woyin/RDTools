"""Project-scoped AI feature and budget settings contracts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator


class ProjectAISettingsUpdate(BaseModel):
    enabled_features: dict[str, bool] = Field(default_factory=dict)
    monthly_token_budget: int | None = Field(default=None, ge=1, le=2_000_000_000)
    monthly_budget_usd: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=6)

    @model_validator(mode="after")
    def validate_one_budget_kind(self):
        if self.monthly_token_budget is not None and self.monthly_budget_usd is not None:
            raise ValueError("每月预算只能选择 token 上限或金额上限")
        return self


class ProjectAIFeature(BaseModel):
    id: str
    name: str
    description: str
    enabled: bool


class ProjectAIUsageFeature(BaseModel):
    feature_id: str
    calls: int
    cost_usd: str | None
    latency_p50_ms: int | None
    latency_p95_ms: int | None
    adoption_rate: float | None = None


class ProjectAIBudget(BaseModel):
    period_start: date
    monthly_token_budget: int | None
    monthly_budget_usd: str | None
    used_tokens: int
    used_cost_usd: str | None
    cost_unknown: bool
    warning_level: str
    usage_percent: float


class ProjectAISettingsResponse(BaseModel):
    features: list[ProjectAIFeature]
    budget: ProjectAIBudget
    usage: list[ProjectAIUsageFeature]
