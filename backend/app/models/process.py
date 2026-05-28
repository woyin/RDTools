"""Development process management models."""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class ProcessMethodology(str, enum.Enum):
    waterfall = "waterfall"
    scrum = "scrum"
    kanban = "kanban"
    hybrid = "hybrid"


class ProcessStatus(str, enum.Enum):
    draft = "draft"
    active = "active"
    archived = "archived"


class ProcessStageType(str, enum.Enum):
    backlog = "backlog"
    analysis = "analysis"
    design = "design"
    development = "development"
    testing = "testing"
    release = "release"
    operation = "operation"
    custom = "custom"


class DevelopmentProcess(BaseModelMixin, Base):
    __tablename__ = "development_processes"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    methodology: Mapped[str] = mapped_column(
        String(50), default=ProcessMethodology.scrum.value
    )
    status: Mapped[str] = mapped_column(String(50), default=ProcessStatus.draft.value)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy: Mapped[str | None] = mapped_column(Text, nullable=True)

    stages: Mapped[list["ProcessStage"]] = relationship(
        back_populates="process", lazy="select", cascade="all, delete-orphan"
    )


class ProcessStage(BaseModelMixin, Base):
    __tablename__ = "process_stages"

    process_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("development_processes.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    stage_type: Mapped[str] = mapped_column(
        String(50), default=ProcessStageType.custom.value
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    entry_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    exit_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    wip_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    process: Mapped["DevelopmentProcess"] = relationship(
        back_populates="stages", lazy="selectin"
    )
