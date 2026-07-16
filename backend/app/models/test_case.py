"""TestCase model."""

from __future__ import annotations

import enum
import uuid

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.requirement import Requirement
    from app.models.user import User
    from app.models.work_item import WorkItem


class TestCasePriority(str, enum.Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class TestCaseStatus(str, enum.Enum):
    draft = "draft"
    ready = "ready"
    passed = "passed"
    failed = "failed"
    blocked = "blocked"
    skipped = "skipped"


class TestCaseType(str, enum.Enum):
    functional = "functional"
    performance = "performance"
    security = "security"
    usability = "usability"
    api = "api"
    integration = "integration"


class TestCase(BaseModelMixin, Base):
    __test__ = False
    __tablename__ = "test_cases"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("requirements.id"), index=True, nullable=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    preconditions: Mapped[str | None] = mapped_column(Text, nullable=True)
    steps: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(
        String(50), default=TestCasePriority.medium.value
    )
    status: Mapped[str] = mapped_column(
        String(50), default=TestCaseStatus.draft.value
    )
    type: Mapped[str] = mapped_column(
        String(50), default=TestCaseType.functional.value
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), index=True, nullable=True
    )
    ai_generated: Mapped[bool] = mapped_column(Boolean, default=False)

    requirement: Mapped["Requirement | None"] = relationship(
        back_populates="test_cases", lazy="selectin"
    )
    work_item: Mapped["WorkItem | None"] = relationship(lazy="selectin")
    assignee: Mapped["User | None"] = relationship(lazy="selectin")
