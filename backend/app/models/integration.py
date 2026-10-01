"""Integration and integration event models."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class IntegrationType(str, enum.Enum):
    github = "github"
    gitlab = "gitlab"
    jenkins = "jenkins"
    github_actions = "github_actions"
    feishu = "feishu"
    dingtalk = "dingtalk"
    slack = "slack"
    generic_webhook = "generic_webhook"


class IntegrationEventType(str, enum.Enum):
    push = "push"
    pull_request = "pull_request"
    pull_request_merge = "pull_request_merge"
    build_started = "build_started"
    build_completed = "build_completed"
    im_command = "im_command"
    im_message = "im_message"
    custom = "custom"


class Integration(BaseModelMixin, Base):
    __tablename__ = "integrations"
    __table_args__ = (
        CheckConstraint(
            "integration_type in ('github', 'gitlab', 'jenkins', 'github_actions', "
            "'feishu', 'dingtalk', 'slack', 'generic_webhook')",
            name="ck_integration_type",
        ),
        Index("ix_integrations_project_type", "project_id", "integration_type"),
        Index("ix_integrations_project_enabled", "project_id", "enabled"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    integration_type: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    config: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    webhook_token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    events: Mapped[list["IntegrationEvent"]] = relationship(
        back_populates="integration", lazy="select", cascade="all, delete-orphan"
    )


class IntegrationEvent(BaseModelMixin, Base):
    __tablename__ = "integration_events"
    __table_args__ = (
        CheckConstraint(
            "event_type in ('push', 'pull_request', 'pull_request_merge', "
            "'build_started', 'build_completed', 'im_command', 'im_message', 'custom')",
            name="ck_integration_event_type",
        ),
        Index("ix_integration_events_integration_processed", "integration_id", "processed"),
        Index("ix_integration_events_external_id", "external_id"),
        Index("ix_integration_events_integration_created", "integration_id", "created_at"),
    )

    integration_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("integrations.id"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)

    integration: Mapped["Integration"] = relationship(back_populates="events", lazy="selectin")


class GitWorkItemLink(BaseModelMixin, Base):
    """Durable commit, branch, and PR associations for a project work item."""

    __tablename__ = "git_work_item_links"
    __table_args__ = (
        UniqueConstraint(
            "integration_id", "link_type", "external_id", "work_item_id",
            name="uq_git_work_item_link_external",
        ),
        Index("ix_git_work_item_links_item_created", "work_item_id", "created_at"),
    )

    integration_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    link_type: Mapped[str] = mapped_column(String(30), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    details: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
