"""Insights API schemas."""

from pydantic import BaseModel


class DeliveryInsightsResponse(BaseModel):
    backlog_count: int
    in_progress_count: int
    done_count: int
    validation_pending_count: int
    validation_failure_count: int
    release_risk_count: int
