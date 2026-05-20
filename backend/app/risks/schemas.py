"""Risk management Pydantic schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class RiskAlertCreate(BaseModel):
    project_id: UUID
    risk_type: str
    severity: str
    title: str
    description: str
    evidence: str
    suggested_action: str | None = None


class RiskAlertUpdate(BaseModel):
    status: str | None = None
    acknowledged_by: UUID | None = None


class RiskAlertResponse(BaseModel):
    id: UUID
    project_id: UUID
    risk_type: str
    severity: str
    title: str
    description: str
    evidence: str
    suggested_action: str | None
    status: str
    acknowledged_by: UUID | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RiskDashboard(BaseModel):
    project_id: UUID
    total_risks: int
    active_risks: int
    acknowledged_risks: int
    resolved_risks: int
    dismissed_risks: int
    risks_by_severity: dict[str, int]
    risks_by_type: dict[str, int]
    top_risks: list[RiskAlertResponse]
    ai_analysis: dict[str, Any] | None = None
