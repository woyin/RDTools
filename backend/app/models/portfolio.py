"""Portfolio model for product lines and customers."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import BaseModelMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.team import Team
    from app.models.work_item import WorkItem


class PortfolioStatus(str, enum.Enum):
    active = "active"
    archived = "archived"


class Portfolio(BaseModelMixin, Base):
    __tablename__ = "portfolios"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default=PortfolioStatus.active.value)

    projects: Mapped[list["Project"]] = relationship(back_populates="portfolio", lazy="selectin")
    teams: Mapped[list["Team"]] = relationship(back_populates="portfolio", lazy="selectin")
    work_items: Mapped[list["WorkItem"]] = relationship(back_populates="portfolio", lazy="selectin")
