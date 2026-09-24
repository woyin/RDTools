"""Schemas for defect root cause draft and adoption (D20)."""

from __future__ import annotations

import uuid
from pydantic import BaseModel, Field


class DefectRootCauseDraftCreate(BaseModel):
    work_item_id: uuid.UUID
    logs: str = ""
    steps_to_reproduce: str = ""


class DefectRootCauseAdoptRequest(BaseModel):
    draft_id: uuid.UUID
    expected_revision: int = 1
    root_cause: str = Field(min_length=1)
    remediation_plan: str = ""


class DefectRootCauseDraftResponse(BaseModel):
    draft_id: uuid.UUID
    work_item_id: uuid.UUID
    project_id: uuid.UUID
    status: str
    revision: int
    facts: list[str] = []
    hypotheses: list[str] = []
    root_cause: str
    remediation_plan: str
