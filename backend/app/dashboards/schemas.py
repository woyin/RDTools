"""Dashboard Pydantic schemas."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.models.dashboard import WidgetType


class DashboardCreate(BaseModel):
    name: str
    project_id: uuid.UUID | None = None
    is_shared: bool = False
    layout: str | None = None


class DashboardUpdate(BaseModel):
    name: str | None = None
    is_shared: bool | None = None
    layout: str | None = None


class DashboardWidgetCreate(BaseModel):
    widget_type: WidgetType = WidgetType.chart_number
    title: str
    config: str | None = None
    position_x: int = 0
    position_y: int = 0
    width: int = 4
    height: int = 3


class DashboardWidgetUpdate(BaseModel):
    widget_type: WidgetType | None = None
    title: str | None = None
    config: str | None = None
    position_x: int | None = None
    position_y: int | None = None
    width: int | None = None
    height: int | None = None


class DashboardWidgetResponse(BaseModel):
    id: uuid.UUID
    dashboard_id: uuid.UUID
    widget_type: str
    title: str
    config: str | None = None
    position_x: int = 0
    position_y: int = 0
    width: int = 4
    height: int = 3
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DashboardResponse(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    project_id: uuid.UUID | None = None
    name: str
    is_shared: bool = False
    layout: str | None = None
    created_at: datetime
    updated_at: datetime
    widgets: list[DashboardWidgetResponse] = []

    model_config = {"from_attributes": True}


class WidgetDataResponse(BaseModel):
    """Response for widget data query."""

    widget_id: uuid.UUID
    widget_type: str
    title: str
    data: Any = None
