"""Durable intent and receipt for publishing a trusted delivery artifact."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class DeliveryPublicationStatus(str, enum.Enum):
    pending = "pending"
    succeeded = "succeeded"
    unknown = "unknown"
    failed = "failed"


class DeliveryPublicationIntent(BaseModelMixin, Base):
    """One immutable request to publish an approved, exact delivery artifact."""

    __tablename__ = "delivery_publication_intents"
    __table_args__ = (
        UniqueConstraint(
            "created_by",
            "operation_id",
            name="uq_publication_created_operation",
        ),
        UniqueConstraint("external_marker", name="uq_publication_external_marker"),
        Index("ix_publication_project_created", "project_id", "created_at"),
        Index("ix_publication_status_lease", "status", "lease_expires_at"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("projects.id"),
        nullable=False,
        index=True,
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("repositories.id"),
        nullable=False,
        index=True,
    )
    artifact_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("delivery_artifacts.id"),
        nullable=False,
        index=True,
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("approval_requests.id"),
        nullable=False,
        index=True,
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("users.id"),
        nullable=False,
    )

    operation_id: Mapped[str] = mapped_column(String(100), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    external_marker: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str] = mapped_column(String(255), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    publication_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    head_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_head_observed_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    target_tree: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    workspace_tree_digest: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DeliveryPublicationStatus.pending.value,
        server_default=DeliveryPublicationStatus.pending.value,
        index=True,
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    lease_token: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)

    provider_pr_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider_pr_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
