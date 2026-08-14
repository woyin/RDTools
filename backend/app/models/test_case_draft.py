"""Test case draft model: persisted AI Draft awaiting human adoption."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.requirement import Requirement
    from app.models.user import User
    from app.models.work_item import WorkItem


class TestCaseDraft(BaseModelMixin, Base):
    __tablename__ = "test_case_drafts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("requirements.id"), nullable=True, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    suggested_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )
    test_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # AI Draft payload: {"test_cases": [...]}; adopting it is the only way it
    # becomes formal TestCase records.
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    accepted: Mapped[bool | None] = mapped_column(Boolean, default=None)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship(lazy="selectin")
    requirement: Mapped["Requirement | None"] = relationship(lazy="selectin")
    work_item: Mapped["WorkItem | None"] = relationship(lazy="selectin")
    suggester: Mapped["User"] = relationship(lazy="selectin")
