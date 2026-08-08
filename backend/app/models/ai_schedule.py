"""AI schedule suggestion model."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.sprint import Sprint
    from app.models.user import User


class AIScheduleSuggestion(BaseModelMixin, Base):
    __tablename__ = "ai_schedule_suggestions"

    sprint_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("sprints.id"), nullable=True, index=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    suggested_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    # The concrete suggestion payload is stored as JSON so callers can assign
    # a dict directly; SQLAlchemy serializes/deserializes it transparently.
    suggestion: Mapped[dict] = mapped_column(JSON, nullable=False)
    accepted: Mapped[bool | None] = mapped_column(Boolean, default=None)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)

    sprint: Mapped["Sprint | None"] = relationship(lazy="selectin")
    project: Mapped["Project"] = relationship(lazy="selectin")
    suggester: Mapped["User"] = relationship(lazy="selectin")
