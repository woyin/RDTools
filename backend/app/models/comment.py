"""Comment model — generic comments for any entity."""

from __future__ import annotations

import uuid

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.user import User


class Comment(BaseModelMixin, Base):
    """Polymorphic comment: works with requirements, sprint_items, etc."""

    __tablename__ = "comments"
    __table_args__ = (
        Index("ix_comments_entity", "entity_type", "entity_id"),
    )

    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("comments.id"), nullable=True, index=True
    )

    author: Mapped["User"] = relationship(lazy="selectin")
    parent: Mapped["Comment | None"] = relationship(
        remote_side="Comment.id", lazy="selectin"
    )
