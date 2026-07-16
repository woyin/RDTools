"""Project role permission model."""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class PermissionResource(str, enum.Enum):
    projects = "projects"
    requirements = "requirements"
    processes = "processes"
    issues = "issues"
    testing = "testing"
    releases = "releases"
    approvals = "approvals"
    analytics = "analytics"
    settings = "settings"
    attachments = "attachments"
    integrations = "integrations"
    work_items = "work_items"
    sprints = "sprints"
    comments = "comments"
    interactions = "interactions"
    dashboards = "dashboards"
    repositories = "repositories"
    code_agent = "code_agent"


class PermissionAction(str, enum.Enum):
    view = "view"
    create = "create"
    edit = "edit"
    delete = "delete"
    approve = "approve"
    administer = "administer"


class RolePermission(BaseModelMixin, Base):
    __tablename__ = "role_permissions"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "role",
            "resource",
            "action",
            name="uq_role_permission_scope",
        ),
    )

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    resource: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    allowed: Mapped[bool] = mapped_column(Boolean, default=False)
