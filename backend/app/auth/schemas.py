"""Auth Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, field_validator

from app.models.user import UserRole


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    """Response for login - may require MFA verification."""
    access_token: str | None = None
    token_type: str = "bearer"
    mfa_required: bool = False
    must_change_password: bool = False
    pending_token: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str
    full_name: str | None = None
    role: UserRole = UserRole.developer

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        if len(v) < 3:
            raise ValueError("用户名至少需要3个字符")
        if len(v) > 50:
            raise ValueError("用户名不能超过50个字符")
        return v


class UserResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str | None = None
    is_active: bool
    role: UserRole
    external_id: str | None = None
    mfa_enabled: bool = False
    must_change_password: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OAuthCallbackResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class MFASetupResponse(BaseModel):
    """Response for MFA setup - includes secret and QR code."""
    secret: str
    uri: str
    qr_code_data_uri: str


class MFAVerifyRequest(BaseModel):
    """Request to verify MFA code during setup or login."""
    code: str
    pending_token: str | None = None
    secret: str | None = None


class MFAVerifyResponse(BaseModel):
    """Response after MFA verification."""
    access_token: str
    token_type: str = "bearer"
    mfa_verified: bool = True


class MFAStatusResponse(BaseModel):
    """MFA status for the current user."""
    mfa_enabled: bool
    mfa_available: bool
