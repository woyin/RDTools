"""Project-scoped Work Item statuses and lifecycle categories."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class WorkflowStatus(BaseModelMixin, Base):
    __tablename__ = "workflow_statuses"
    __table_args__ = (
        UniqueConstraint("project_id", "key", name="uq_workflow_status_project_key"),
        CheckConstraint(
            "category IN ('todo', 'in_progress', 'done')",
            name="ck_workflow_status_category",
        ),
        CheckConstraint("position >= 0", name="ck_workflow_status_position"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
