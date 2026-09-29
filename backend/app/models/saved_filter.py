"""Saved search filter definitions."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class SavedFilter(BaseModelMixin, Base):
    __tablename__ = "saved_filters"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # JR-U06: RQL text is the source of truth; ``conditions`` (legacy JSON)
    # is kept for one version so a rollback can restore the old reader.
    rql: Mapped[str | None] = mapped_column(Text, nullable=True)
    conditions: Mapped[dict] = mapped_column(Text, nullable=False)
    sort: Mapped[dict | None] = mapped_column(Text, nullable=True)
