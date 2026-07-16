"""Test execution models linked to work items."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.release import Release
    from app.models.sprint import Sprint
    from app.models.test_case import TestCase
    from app.models.user import User
    from app.models.work_item import WorkItem


class TestRunStatus(str, enum.Enum):
    planned = "planned"
    in_progress = "in_progress"
    completed = "completed"
    blocked = "blocked"
    cancelled = "cancelled"


class TestRunResultStatus(str, enum.Enum):
    not_run = "not_run"
    passed = "passed"
    failed = "failed"
    blocked = "blocked"
    skipped = "skipped"


class TestRun(BaseModelMixin, Base):
    __tablename__ = "test_runs"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default=TestRunStatus.planned.value)
    sprint_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("sprints.id"), nullable=True, index=True)
    release_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("releases.id"), nullable=True, index=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship(lazy="selectin")
    work_item: Mapped["WorkItem | None"] = relationship(lazy="selectin")
    sprint: Mapped["Sprint | None"] = relationship(lazy="selectin")
    release: Mapped["Release | None"] = relationship(lazy="selectin")
    owner: Mapped["User | None"] = relationship(lazy="selectin")
    results: Mapped[list["TestRunResult"]] = relationship(
        back_populates="run", lazy="select", cascade="all, delete-orphan"
    )


class TestRunResult(BaseModelMixin, Base):
    __tablename__ = "test_run_results"

    run_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("test_runs.id"), nullable=False, index=True
    )
    test_case_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("test_cases.id"), nullable=True, index=True
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(50), default=TestRunResultStatus.not_run.value)
    actual_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_analysis: Mapped[str | None] = mapped_column(Text, nullable=True)
    bug_work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("work_items.id"), nullable=True, index=True
    )
    executed_by_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    run: Mapped["TestRun"] = relationship(back_populates="results", lazy="selectin")
    test_case: Mapped["TestCase | None"] = relationship(lazy="selectin")
    work_item: Mapped["WorkItem | None"] = relationship(foreign_keys=[work_item_id], lazy="selectin")
    bug_work_item: Mapped["WorkItem | None"] = relationship(foreign_keys=[bug_work_item_id], lazy="selectin")
    executed_by: Mapped["User | None"] = relationship(lazy="selectin")
