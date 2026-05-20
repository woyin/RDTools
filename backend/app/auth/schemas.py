"""Auth Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr

from app.models.user import UserRole


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    full_name: str | None = None
    role: UserRole = UserRole.developer


class UserResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str | None = None
    is_active: bool
    role: UserRole
    external_id: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OAuthCallbackResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
