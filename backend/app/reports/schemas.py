"""Report export Pydantic schemas."""

import uuid
from typing import Any

from pydantic import BaseModel


class ReportExportRequest(BaseModel):
    """Request body for report export."""

    report_type: str  # burndown, burnup, velocity, defect_metrics, defect_trend, etc.
    title: str = "Report"
    project_id: uuid.UUID | None = None
    sprint_id: uuid.UUID | None = None
    filters: dict[str, Any] | None = None
