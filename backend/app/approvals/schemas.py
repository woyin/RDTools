"""Approval Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.approval import ApprovalEntityType, ApprovalStatus


class ApprovalCreate(BaseModel):
    project_id: uuid.UUID
    entity_type: ApprovalEntityType = ApprovalEntityType.custom
    entity_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    approver_id: uuid.UUID | None = None


class ApprovalUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    status: ApprovalStatus | None = None
    approver_id: uuid.UUID | None = None
    decision_notes: str | None = None
    ai_review: str | None = None


class ApprovalDecision(BaseModel):
    status: ApprovalStatus
    decision_notes: str | None = None
    risk_override_reason: str | None = Field(default=None, max_length=2000)


class ApprovalResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    entity_type: ApprovalEntityType
    entity_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    status: ApprovalStatus
    requester_id: uuid.UUID
    approver_id: uuid.UUID | None = None
    decision_notes: str | None = None
    decided_at: datetime | None = None
    ai_review: str | None = None
    created_at: datetime
    updated_at: datetime
    # Structured payload for agent approvals (diff, changed_files, tool, ...).
    # Stored as a JSON string in DB; parsed by the frontend for rendering.
    payload: dict | list | None = None
    approval_manifest: dict | None = None
    approval_manifest_hash: str | None = None

    model_config = {"from_attributes": True}


class ApprovalAIReviewRequest(BaseModel):
    include_risks: bool = True
    include_checklist: bool = True
