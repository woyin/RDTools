"""Approval and governance models."""

from __future__ import annotations

import enum
import json
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class ApprovalEntityType(str, enum.Enum):
    requirement = "requirement"
    process = "process"
    issue = "issue"
    test_run = "test_run"
    release = "release"
    custom = "custom"


class ApprovalStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    cancelled = "cancelled"


class ApprovalRequest(BaseModelMixin, Base):
    __tablename__ = "approval_requests"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(
        String(50), default=ApprovalEntityType.custom.value
    )
    entity_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default=ApprovalStatus.pending.value
    )
    requester_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    approver_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=True, index=True
    )
    decision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ai_review: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Structured payload for agent-originated approvals (e.g. open_pr):
    # carries {tool, arguments, diff, changed_files, summary} as JSON so the
    # frontend can render a proper diff view instead of flattened text.
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Immutable authorization scope and tamper-evident digest for managed
    # agent actions. Legacy/business approvals leave these fields empty.
    approval_manifest_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    @property
    def payload(self):
        """Parsed payload_json (dict/list or None). Read by ApprovalResponse."""
        if not self.payload_json:
            return None
        try:
            return json.loads(self.payload_json)
        except (json.JSONDecodeError, TypeError):
            return None

    @property
    def approval_manifest(self):
        """Parsed immutable authorization scope, if one is stored."""
        if not self.approval_manifest_json:
            return None
        try:
            value = json.loads(self.approval_manifest_json)
        except (json.JSONDecodeError, TypeError):
            return None
        return value if isinstance(value, dict) else None

    requester = relationship("User", foreign_keys=[requester_id], lazy="selectin")
    approver = relationship("User", foreign_keys=[approver_id], lazy="selectin")
