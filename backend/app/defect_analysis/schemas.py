"""Defect analysis Pydantic schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel


class DefectMetrics(BaseModel):
    """High-level defect metrics for a project."""

    project_id: uuid.UUID
    total_defects: int = 0
    open_defects: int = 0
    resolved_defects: int = 0
    closed_defects: int = 0
    avg_resolution_days: float = 0.0


class DefectTrendPoint(BaseModel):
    """Single day's defect trend data."""

    date: date
    opened: int = 0
    resolved: int = 0
    cumulative_open: int = 0


class DefectTrend(BaseModel):
    """Defect trend over time."""

    project_id: uuid.UUID
    trend: list[DefectTrendPoint] = []


class DefectDistribution(BaseModel):
    """Defect distribution by various dimensions."""

    project_id: uuid.UUID
    by_severity: dict[str, int] = {}
    by_status: dict[str, int] = {}
    by_assignee: dict[str, int] = {}
