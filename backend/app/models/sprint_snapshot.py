"""Sprint snapshot model for daily burndown/burnup tracking."""

from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, Float, ForeignKey, Integer, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.sprint import Sprint


class SprintSnapshot(BaseModelMixin, Base):
    __tablename__ = "sprint_snapshots"

    sprint_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("sprints.id"), nullable=False, index=True
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_items: Mapped[int] = mapped_column(Integer, default=0)
    completed_items: Mapped[int] = mapped_column(Integer, default=0)
    total_points: Mapped[float] = mapped_column(Float, default=0)
    completed_points: Mapped[float] = mapped_column(Float, default=0)
    remaining_hours: Mapped[float] = mapped_column(Float, default=0)
    # Daily item identity and category preserve scope changes and real flow
    # history. NULL distinguishes legacy aggregate snapshots from snapshots
    # that actually contain per-item history.
    snapshot_items: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)

    sprint: Mapped["Sprint"] = relationship(lazy="selectin")

    __table_args__ = (
        UniqueConstraint(
            "sprint_id", "snapshot_date",
            name="uq_sprint_snapshot_sprint_date"
        ),
    )
