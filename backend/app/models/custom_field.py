"""Custom field definitions and values for work items."""

from __future__ import annotations

import enum
import uuid
from datetime import date

from sqlalchemy import Date, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class CustomFieldType(str, enum.Enum):
    text = "text"
    number = "number"
    date = "date"
    select = "select"
    multi_select = "multi_select"
    user = "user"
    url = "url"


class CustomField(BaseModelMixin, Base):
    __tablename__ = "custom_fields"

    project_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    field_key: Mapped[str] = mapped_column(String(100), nullable=False)
    field_type: Mapped[str] = mapped_column(String(50), nullable=False)
    options: Mapped[dict | None] = mapped_column(Text, nullable=True)
    required: Mapped[bool] = mapped_column(default=False)
    default_value: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    values: Mapped[list["CustomFieldValue"]] = relationship(
        back_populates="field", lazy="selectin", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("project_id", "field_key", name="uq_custom_field_project_key"),
    )


class CustomFieldValue(BaseModelMixin, Base):
    __tablename__ = "custom_field_values"

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("custom_fields.id", ondelete="CASCADE"), nullable=False, index=True
    )
    value_text: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    value_number: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    value_json: Mapped[dict | None] = mapped_column(Text, nullable=True)

    field: Mapped["CustomField"] = relationship(back_populates="values", lazy="selectin")

    __table_args__ = (
        UniqueConstraint("work_item_id", "field_id", name="uq_field_value_item_field"),
    )
