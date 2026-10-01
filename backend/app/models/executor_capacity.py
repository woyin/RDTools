"""Executor capacity configuration for humans and agents (T04).

Models human and agent capacity separately:
- Humans have available daily hours and maximum concurrent review slots.
- Agents have maximum concurrency limits, token budgets, and timeout limits.
"""

from __future__ import annotations

import enum
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Float, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import TimezoneAwareModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.sprint import Sprint
    from app.models.user import User


class CapacityKind(str, enum.Enum):
    human = "human"
    agent = "agent"


class ExecutorCapacity(TimezoneAwareModelMixin, Base):
    __tablename__ = "executor_capacities"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sprint_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("sprints.id", ondelete="CASCADE"), nullable=True, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    capacity_kind: Mapped[str] = mapped_column(
        String(50), nullable=False, default=CapacityKind.human.value
    )

    # Human capacity metrics
    available_hours_per_day: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_review_slots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Fraction of this person's total human capacity reserved for this
    # project. NULL means the project share has not been configured.
    capacity_share: Mapped[float | None] = mapped_column(Float, nullable=True)
    unavailable_dates: Mapped[list[str]] = mapped_column(
        JSON, default=list, server_default="[]", nullable=False
    )

    # Agent execution limits & budgets
    max_concurrency: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timeout_seconds_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)

    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    project: Mapped["Project"] = relationship(lazy="selectin")
    sprint: Mapped["Sprint | None"] = relationship(lazy="selectin")
    user: Mapped["User"] = relationship(lazy="selectin")
