"""Teams Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.team import MemberRole, TeamRole, TeamStatus


class TeamCreate(BaseModel):
    name: str
    key: str
    description: str | None = None
    status: TeamStatus = TeamStatus.active
    portfolio_id: uuid.UUID | None = None


class TeamUpdate(BaseModel):
    name: str | None = None
    key: str | None = None
    description: str | None = None
    status: TeamStatus | None = None
    portfolio_id: uuid.UUID | None = None


class TeamResponse(BaseModel):
    id: uuid.UUID
    name: str
    key: str
    description: str | None = None
    status: TeamStatus
    portfolio_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TeamMemberAdd(BaseModel):
    user_id: uuid.UUID
    role: TeamRole = TeamRole.member


class TeamMemberUpdate(BaseModel):
    role: TeamRole


class TeamMemberResponse(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    created_at: datetime
    username: str | None = None
    full_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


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
    user_kind: str = "human"

    model_config = ConfigDict(from_attributes=True)


class UserListResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str | None = None
    role: str
    user_kind: str = "human"

    model_config = ConfigDict(from_attributes=True)

    model_config = ConfigDict(from_attributes=True)
