"""Machine-executable acceptance criteria (S01, R21).

Structured Given-When-Then rules attached to a work item so agents can be
verified against deterministic assertions instead of self-assessed prose.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class AssertionType(str, enum.Enum):
    unit_test = "unit_test"
    api_contract = "api_contract"
    regex_output = "regex_output"
    manual_observation = "manual_observation"


class SpecStatus(str, enum.Enum):
    unverified = "unverified"
    passed = "passed"
    failed = "failed"


AUTO_VERIFIABLE_ASSERTIONS = {
    AssertionType.unit_test.value,
    AssertionType.api_contract.value,
    AssertionType.regex_output.value,
}


class ExecutableSpec(BaseModelMixin, Base):
    """One machine-verifiable acceptance rule bound to a work item."""

    __tablename__ = "executable_specs"
    __table_args__ = (
        Index("ix_executable_specs_work_item", "work_item_id", "created_at"),
        Index("uq_executable_specs_rule_id", "rule_id", unique=True),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False
    )
    # Stable identifier reused across revisions of the same rule.
    rule_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)

    given_clause: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    when_clause: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    then_clause: Mapped[str] = mapped_column(String(500), nullable=False)

    assertion_type: Mapped[str] = mapped_column(
        String(50), nullable=False, default=AssertionType.manual_observation.value
    )
    # Machine-readable assertion payload (e.g. regex pattern, API contract).
    assertion_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    auto_verifiable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SpecStatus.unverified.value
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def validate(self) -> None:
        """A rule must declare a then-clause; auto-verifiable rules need a
        machine-readable assertion type (S01 acceptance)."""
        if not (self.then_clause or "").strip():
            raise ValueError("executable spec requires a non-empty then_clause")
        if self.auto_verifiable and self.assertion_type not in AUTO_VERIFIABLE_ASSERTIONS:
            raise ValueError(
                f"auto_verifiable spec requires a machine-readable assertion_type, "
                f"got {self.assertion_type!r}"
            )
