"""Wiki models: WikiSpace, WikiPage, WikiPageVersion, WikiComment."""

from __future__ import annotations

import uuid
from datetime import datetime

from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User


class WikiSpace(BaseModelMixin, Base):
    __tablename__ = "wiki_spaces"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon: Mapped[str | None] = mapped_column(String(50), nullable=True)

    project: Mapped["Project"] = relationship(lazy="selectin")
    pages: Mapped[list["WikiPage"]] = relationship(
        back_populates="space", lazy="select", cascade="all, delete-orphan"
    )


class WikiPage(BaseModelMixin, Base):
    __tablename__ = "wiki_pages"

    space_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("wiki_spaces.id"), nullable=False, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("wiki_pages.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    author_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_archived: Mapped[bool] = mapped_column(default=False)

    space: Mapped["WikiSpace"] = relationship(back_populates="pages", lazy="selectin")
    parent: Mapped["WikiPage | None"] = relationship(
        back_populates="children", remote_side="WikiPage.id", lazy="selectin"
    )
    children: Mapped[list["WikiPage"]] = relationship(
        back_populates="parent", lazy="select"
    )
    author: Mapped["User"] = relationship(lazy="selectin")
    versions: Mapped[list["WikiPageVersion"]] = relationship(
        back_populates="page", lazy="noload", cascade="all, delete-orphan"
    )
    comments: Mapped[list["WikiComment"]] = relationship(
        back_populates="page", lazy="noload", cascade="all, delete-orphan"
    )


class WikiPageVersion(BaseModelMixin, Base):
    __tablename__ = "wiki_page_versions"

    page_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("wiki_pages.id"), nullable=False, index=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    edited_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    edit_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)

    page: Mapped["WikiPage"] = relationship(back_populates="versions", lazy="selectin")
    editor: Mapped["User"] = relationship(lazy="selectin")


class WikiComment(BaseModelMixin, Base):
    __tablename__ = "wiki_comments"

    page_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("wiki_pages.id"), nullable=False
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("wiki_comments.id"), nullable=True
    )

    page: Mapped["WikiPage"] = relationship(back_populates="comments", lazy="selectin")
    author: Mapped["User"] = relationship(lazy="selectin")
    parent: Mapped["WikiComment | None"] = relationship(
        remote_side="WikiComment.id", lazy="selectin"
    )
