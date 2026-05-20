"""Dashboard and DashboardWidget models for custom analytics dashboards."""

from __future__ import annotations

import enum
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User


class WidgetType(str, enum.Enum):
    chart_number = "chart_number"
    chart_line = "chart_line"
    chart_bar = "chart_bar"
    chart_pie = "chart_pie"
    chart_area = "chart_area"
    list_recent = "list_recent"
    chart_burndown = "chart_burndown"
    custom_query = "custom_query"


class Dashboard(BaseModelMixin, Base):
    __tablename__ = "dashboards"

    owner_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    layout: Mapped[str | None] = mapped_column(Text, nullable=True)

    owner: Mapped["User"] = relationship(lazy="selectin")
    project: Mapped["Project | None"] = relationship(lazy="selectin")
    widgets: Mapped[list["DashboardWidget"]] = relationship(
        back_populates="dashboard", lazy="selectin", cascade="all, delete-orphan"
    )


class DashboardWidget(BaseModelMixin, Base):
    __tablename__ = "dashboard_widgets"

    dashboard_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("dashboards.id"), nullable=False, index=True
    )
    widget_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    config: Mapped[str | None] = mapped_column(Text, nullable=True)
    position_x: Mapped[int] = mapped_column(Integer, default=0)
    position_y: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[int] = mapped_column(Integer, default=4)
    height: Mapped[int] = mapped_column(Integer, default=3)

    dashboard: Mapped["Dashboard"] = relationship(back_populates="widgets", lazy="selectin")
