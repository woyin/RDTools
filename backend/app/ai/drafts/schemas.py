"""Typed AI draft schemas (D08).

Each draft kind owns a payload validator. Unknown kinds are rejected at
creation — a generic dict payload with no owner can never persist.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.ai_draft import AIDraftKind, AIDraftStatus

# Minimal payload contracts per kind; concrete kinds extend these checks in
# their own modules as they adopt the shared base.
_KIND_SCHEMAS: dict[AIDraftKind, list[str]] = {
    AIDraftKind.intake: ["title"],
    AIDraftKind.schedule: ["items"],
    AIDraftKind.sdlc: ["requirements"],
    AIDraftKind.test_summary: ["summary"],
    AIDraftKind.defect_analysis: ["analysis"],
}


class AIDraftCreate(BaseModel):
    kind: AIDraftKind
    project_id: uuid.UUID
    payload: dict
    source_ref: str | None = Field(default=None, max_length=255)
    source_revision: int | None = None
    source_hash: str | None = None
    generation_mode: str | None = None
    generation_model: str | None = None
    prompt_version: str = "unknown"

    def validate_payload(self) -> None:
        """Strictly validate the payload against the kind's contract."""
        kind = AIDraftKind(self.kind)
        required = _KIND_SCHEMAS[kind]
        missing = [key for key in required if key not in self.payload]
        if missing:
            raise ValueError(f"payload 缺少字段: {missing}")


class AIDraftResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    status: AIDraftStatus
    payload_schema_version: int
    payload: dict
    revision: int
    source_ref: str | None = None
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AIDraftDecisionRequest(BaseModel):
    decision: str  # accept | reject
    expected_revision: int = Field(ge=1)
    operation_id: str | None = Field(default=None, max_length=100)
    note: str | None = None
