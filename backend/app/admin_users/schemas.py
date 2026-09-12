"""Schemas for administrator-managed user lifecycle."""

import uuid

from pydantic import BaseModel, Field

from app.auth.schemas import UserCreate
from app.models.user import UserRole


class AdminUserCreate(UserCreate):
    must_change_password: bool = True


class AdminUserUpdate(BaseModel):
    full_name: str | None = None
    role: UserRole | None = None
    is_active: bool | None = None


class AdminPasswordReset(BaseModel):
    new_password: str


class AgentIdentityCreate(BaseModel):
    """Provision one managed agent identity with a scoped project grant."""

    username: str = Field(min_length=3, max_length=50, pattern=r"^[a-z0-9_-]+$")
    agent_name: str = Field(min_length=2, max_length=100)
    full_name: str | None = None
    project_ids: list[uuid.UUID] = Field(default_factory=list)
    tool_scopes: list[str] = Field(default_factory=list)


class AgentIdentityResponse(BaseModel):
    id: uuid.UUID
    username: str
    agent_name: str
    project_ids: list[uuid.UUID]
    tool_scopes: list[str]
    is_active: bool


class AgentKeyIssuedResponse(AgentIdentityResponse):
    """The only response that ever contains the raw API key."""

    api_key: str


class AgentDeactivateRequest(BaseModel):
    reason: str | None = None
