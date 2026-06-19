"""Project Template model — predefined project configurations."""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class TemplateType(str, enum.Enum):
    scrum = "scrum"
    kanban = "kanban"
    bug_tracking = "bug_tracking"
    simple = "simple"
    custom = "custom"


class ProjectTemplate(BaseModelMixin, Base):
    """Predefined project configuration template."""

    __tablename__ = "project_templates"

    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    template_type: Mapped[str] = mapped_column(
        String(50), default=TemplateType.simple.value, index=True
    )
    icon: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # JSON: default workflow transitions
    workflow_config: Mapped[str | None] = mapped_column(Text, nullable=True)
    # JSON: default custom fields to create
    custom_fields_config: Mapped[str | None] = mapped_column(Text, nullable=True)
    # JSON: default board/kanban config (columns, WIP limits)
    board_config: Mapped[str | None] = mapped_column(Text, nullable=True)
    # JSON: default issue types and their settings
    issue_types_config: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
