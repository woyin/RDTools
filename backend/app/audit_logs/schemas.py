"""Audit log Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class AuditLogFilter(BaseModel):
    action: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    user_id: uuid.UUID | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID | None = None
    action: str
    entity_type: str
    entity_id: str | None = None
    changes: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
