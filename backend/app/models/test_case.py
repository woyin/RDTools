"""TestCase model."""

import enum
import uuid

from sqlalchemy import Boolean, Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import BaseModelMixin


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
    __tablename__ = "test_cases"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("requirements.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    preconditions: Mapped[str | None] = mapped_column(Text, nullable=True)
    steps: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[TestCasePriority] = mapped_column(
        Enum(TestCasePriority), default=TestCasePriority.medium
    )
    status: Mapped[TestCaseStatus] = mapped_column(
        Enum(TestCaseStatus), default=TestCaseStatus.draft
    )
    type: Mapped[TestCaseType] = mapped_column(
        Enum(TestCaseType), default=TestCaseType.functional
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    ai_generated: Mapped[bool] = mapped_column(Boolean, default=False)

    requirement: Mapped["Requirement | None"] = relationship(  # noqa: F821
        back_populates="test_cases", lazy="selectin"
    )
    assignee: Mapped["User | None"] = relationship(lazy="selectin")  # noqa: F821
