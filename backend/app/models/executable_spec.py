"""Machine-executable acceptance criteria (S01, R21).

Structured Given-When-Then rules attached to a work item so agents can be
verified against deterministic assertions instead of self-assessed prose.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import TimezoneAwareModelMixin


class AssertionType(str, enum.Enum):
    unit_test = "unit_test"
    api_contract = "api_contract"
    regex_output = "regex_output"
    manual_observation = "manual_observation"


class SpecStatus(str, enum.Enum):
    unverified = "unverified"
    legacy_unverified = "legacy_unverified"
    passed = "passed"
    failed = "failed"


AUTO_VERIFIABLE_ASSERTIONS = {
    AssertionType.unit_test.value,
    AssertionType.api_contract.value,
    AssertionType.regex_output.value,
}

# Types describe desired assertions, not installed execution capability. Add a
# type only when a trusted, version-bound receipt adapter exists (AN-I06).
SUPPORTED_AUTOMATED_ASSERTIONS: frozenset[str] = frozenset()


class ExecutableSpec(TimezoneAwareModelMixin, Base):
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
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # Null only for legacy rows that have not been validated under the versioned contract.
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_method: Mapped[str] = mapped_column(
        String(20), nullable=False, default="manual", server_default="manual"
    )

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

    @property
    def verification_unavailable_reason(self) -> str | None:
        if self.verification_method != "automated":
            return None
        if self.assertion_payload is None:
            return "missing_assertion_payload"
        if self.assertion_type not in SUPPORTED_AUTOMATED_ASSERTIONS:
            return f"unsupported:{self.assertion_type}"
        return None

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
