"""User model."""

import enum
import uuid

from sqlalchemy import Boolean, Enum, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import BaseModelMixin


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
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole), default=UserRole.developer
    )
    external_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, unique=True
    )

    owned_projects: Mapped[list["Project"]] = relationship(  # noqa: F821
        back_populates="owner", lazy="selectin"
    )
