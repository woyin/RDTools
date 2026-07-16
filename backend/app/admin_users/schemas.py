"""Schemas for administrator-managed user lifecycle."""

from pydantic import BaseModel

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
