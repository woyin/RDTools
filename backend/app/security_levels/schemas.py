"""Security Level Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SecurityLevelCreate(BaseModel):
    name: str
    description: str | None = None
    allowed_roles: str = "owner,admin"


class SecurityLevelUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    allowed_roles: str | None = None


class SecurityLevelResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None = None
    allowed_roles: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WorkItemSecuritySet(BaseModel):
    security_level_id: uuid.UUID | None = None  # None to remove
