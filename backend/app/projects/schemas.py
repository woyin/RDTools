"""Project Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.project import ProjectStatus


class ProjectCreate(BaseModel):
    name: str
    key: str | None = None
    description: str | None = None
    status: ProjectStatus = ProjectStatus.active
    portfolio_id: uuid.UUID | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    # JR-M01: renamable while the project has no work items — the service
    # answers 409 once item keys would be orphaned.
    key: str | None = None
    description: str | None = None
    status: ProjectStatus | None = None
    portfolio_id: uuid.UUID | None = None


class ProjectResponse(BaseModel):
    id: uuid.UUID
    name: str
    key: str
    description: str | None = None
    status: ProjectStatus
    owner_id: uuid.UUID
    portfolio_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
