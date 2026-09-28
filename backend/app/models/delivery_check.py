"""Provider check attempts tied to an exact repository, PR and revision."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class DeliveryCheckStatus(str, enum.Enum):
    queued = "queued"
    in_progress = "in_progress"
    completed = "completed"


class DeliveryCheckAttempt(BaseModelMixin, Base):
    """One provider-reported execution attempt for a named PR check."""

    __tablename__ = "delivery_check_attempts"
    __table_args__ = (
        UniqueConstraint(
            "integration_id",
            "repository_id",
            "pull_request_number",
            "head_sha",
            "check_name",
            "provider_run_id",
            "attempt_number",
            name="uq_delivery_check_provider_attempt",
        ),
        Index(
            "ix_delivery_check_revision_identity",
            "repository_id",
            "pull_request_number",
            "head_sha",
            "check_name",
            "attempt_number",
        ),
        Index(
            "ix_delivery_check_pr_updated",
            "repository_id",
            "pull_request_number",
            "provider_updated_at",
        ),
    )

    integration_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    publication_intent_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("delivery_publication_intents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    pull_request_number: Mapped[int] = mapped_column(Integer, nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    check_name: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_run_id: Mapped[str] = mapped_column(String(255), nullable=False)
    attempt_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(255), nullable=False)
    check_status: Mapped[str] = mapped_column(String(30), nullable=False)
    conclusion: Mapped[str | None] = mapped_column(String(50), nullable=True)
    details_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    provider_created_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    provider_updated_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    raw_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
