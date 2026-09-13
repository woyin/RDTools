"""Delivery artifact persistence (P02).

Persists the evidence a review/approval was based on: the full change
snapshot (per P01), base/head revisions or target tree, content digests,
sizes and a storage reference into a controlled path inside the existing
persistent volume. Reads are authorized through the owning project.
Artifacts are immutable — the same digest may be deduplicated (reused) but
the originating run/snapshot links are preserved.
"""

from __future__ import annotations

import uuid

from sqlalchemy import JSON, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class DeliveryArtifact(BaseModelMixin, Base):
    """Immutable evidence blob metadata + controlled storage reference."""

    __tablename__ = "delivery_artifacts"
    __table_args__ = (
        Index("ix_delivery_artifacts_project_created", "project_id", "created_at"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    # Origin: the run and attempt that produced the artifact.
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("coding_agent_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False
    )

    # What the evidence is: change_snapshot | diff | summary | log
    kind: Mapped[str] = mapped_column(String(50), nullable=False)

    # Lineage: base/head revisions, or the target tree digest when the
    # workspace had no commits.
    base_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    head_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_tree: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Content identity.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)

    # Controlled storage reference INSIDE the existing persistent volume
    # (never a credential, never a remote URL).
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)

    # The originating snapshot manifest (paths, change kinds, digests).
    manifest: Mapped[dict | None] = mapped_column(JSON, nullable=True)
