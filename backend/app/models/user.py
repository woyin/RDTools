"""User model."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project

class UserRole(str, enum.Enum):
    admin = "admin"
    manager = "manager"
    developer = "developer"
    tester = "tester"

class User(BaseModelMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    auth_epoch: Mapped[int] = mapped_column(Integer, default=0)
    role: Mapped[str] = mapped_column(String(50), default=UserRole.developer.value)
    external_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, unique=True
    )

    # MFA fields
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Password history (last 5 hashes to prevent reuse)
    password_history: Mapped[str | None] = mapped_column(String(1500), nullable=True)

    owned_projects: Mapped[list["Project"]] = relationship(
        back_populates="owner", lazy="select"
    )
