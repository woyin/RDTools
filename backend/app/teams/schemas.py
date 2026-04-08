"""Teams Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.team import MemberRole


class MemberAdd(BaseModel):
    user_id: uuid.UUID
    role: MemberRole = MemberRole.member


class MemberUpdate(BaseModel):
    role: MemberRole


class MemberResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    created_at: datetime
    username: str | None = None
    full_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class UserListResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str | None = None
    role: str

    model_config = ConfigDict(from_attributes=True)
