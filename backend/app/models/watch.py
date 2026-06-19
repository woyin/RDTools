"""Watch and Vote models — users can watch/vote on any entity."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.user import User


class Watch(BaseModelMixin, Base):
    """User watches an entity for change notifications."""

    __tablename__ = "watches"
    __table_args__ = (
        UniqueConstraint("user_id", "entity_type", "entity_id", name="uq_watch_user_entity"),
        Index("ix_watch_entity", "entity_type", "entity_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)

    user: Mapped["User"] = relationship(lazy="selectin")


class Vote(BaseModelMixin, Base):
    """User votes on an entity (typically idea / decision_follow_up types)."""

    __tablename__ = "votes"
    __table_args__ = (
        UniqueConstraint("user_id", "entity_type", "entity_id", name="uq_vote_user_entity"),
        Index("ix_vote_entity", "entity_type", "entity_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)

    user: Mapped["User"] = relationship(lazy="selectin")
