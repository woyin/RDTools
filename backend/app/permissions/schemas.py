"""Permission Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.permission import PermissionAction, PermissionResource


class RolePermissionCreate(BaseModel):
    project_id: uuid.UUID | None = None
    role: str
    resource: PermissionResource
    action: PermissionAction
    allowed: bool = False


class RolePermissionUpdate(BaseModel):
    allowed: bool


class RolePermissionResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None = None
    role: str
    resource: PermissionResource
    action: PermissionAction
    allowed: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class PermissionMatrixResponse(BaseModel):
    project_id: uuid.UUID | None = None
    roles: list[str]
    resources: list[str]
    actions: list[str]
    permissions: list[RolePermissionResponse]
