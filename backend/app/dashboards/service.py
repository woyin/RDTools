"""Dashboard service: CRUD for dashboards and widgets."""

import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.dashboard import Dashboard, DashboardWidget
from app.dashboards.schemas import (
    DashboardCreate,
    DashboardUpdate,
    DashboardWidgetCreate,
    DashboardWidgetUpdate,
)


class DashboardService:
    """Business logic for dashboards and widgets."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_dashboard(
        self, data: DashboardCreate, user_id: uuid.UUID
    ) -> Dashboard:
        dashboard = Dashboard(
            owner_id=user_id,
            **data.model_dump(),
        )
        self.db.add(dashboard)
        await self.db.flush()
        result = await self.db.execute(
            select(Dashboard)
            .options(selectinload(Dashboard.widgets))
            .where(Dashboard.id == dashboard.id)
        )
        return result.scalar_one()

    async def list_dashboards(
        self,
        user_id: uuid.UUID,
        project_id: uuid.UUID | None = None,
    ) -> list[Dashboard]:
        query = select(Dashboard).options(selectinload(Dashboard.widgets)).where(Dashboard.owner_id == user_id)
        if project_id:
            query = query.where(Dashboard.project_id == project_id)
        result = await self.db.execute(query)
        return result.scalars().all()

    async def get_dashboard(
        self, dashboard_id: uuid.UUID, user_id: uuid.UUID
    ) -> Dashboard | None:
        result = await self.db.execute(
            select(Dashboard).options(selectinload(Dashboard.widgets)).where(
                Dashboard.id == dashboard_id,
                Dashboard.owner_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_dashboard(
        self,
        dashboard_id: uuid.UUID,
        data: DashboardUpdate,
        user_id: uuid.UUID,
    ) -> Dashboard | None:
        dashboard = await self.get_dashboard(dashboard_id, user_id)
        if not dashboard:
            return None
        update_data = data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(dashboard, field, value)
        await self.db.flush()
        result = await self.db.execute(
            select(Dashboard)
            .options(selectinload(Dashboard.widgets))
            .where(Dashboard.id == dashboard_id)
        )
        return result.scalar_one()

    async def delete_dashboard(
        self, dashboard_id: uuid.UUID, user_id: uuid.UUID
    ) -> bool:
        dashboard = await self.get_dashboard(dashboard_id, user_id)
        if not dashboard:
            return False
        await self.db.delete(dashboard)
        await self.db.flush()
        return True

    async def add_widget(
        self,
        dashboard_id: uuid.UUID,
        data: DashboardWidgetCreate,
        user_id: uuid.UUID,
    ) -> DashboardWidget | None:
        dashboard = await self.get_dashboard(dashboard_id, user_id)
        if not dashboard:
            return None
        widget = DashboardWidget(
            dashboard_id=dashboard_id,
            **data.model_dump(),
        )
        self.db.add(widget)
        await self.db.flush()
        await self.db.refresh(widget)
        return widget

    async def list_widgets(
        self, dashboard_id: uuid.UUID, user_id: uuid.UUID
    ) -> list[DashboardWidget] | None:
        dashboard = await self.get_dashboard(dashboard_id, user_id)
        if not dashboard:
            return None
        result = await self.db.execute(
            select(DashboardWidget).where(
                DashboardWidget.dashboard_id == dashboard_id
            )
        )
        return list(result.scalars().all())

    async def update_widget(
        self,
        dashboard_id: uuid.UUID,
        widget_id: uuid.UUID,
        data: DashboardWidgetUpdate,
        user_id: uuid.UUID,
    ) -> DashboardWidget | None:
        dashboard = await self.get_dashboard(dashboard_id, user_id)
        if not dashboard:
            return None
        result = await self.db.execute(
            select(DashboardWidget).where(
                DashboardWidget.id == widget_id,
                DashboardWidget.dashboard_id == dashboard_id,
            )
        )
        widget = result.scalar_one_or_none()
        if not widget:
            return None
        update_data = data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(widget, field, value)
        await self.db.flush()
        await self.db.refresh(widget)
        return widget

    async def delete_widget(
        self,
        dashboard_id: uuid.UUID,
        widget_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> bool:
        dashboard = await self.get_dashboard(dashboard_id, user_id)
        if not dashboard:
            return False
        result = await self.db.execute(
            select(DashboardWidget).where(
                DashboardWidget.id == widget_id,
                DashboardWidget.dashboard_id == dashboard_id,
            )
        )
        widget = result.scalar_one_or_none()
        if not widget:
            return False
        await self.db.delete(widget)
        await self.db.flush()
        return True

    async def get_widget_data(
        self,
        dashboard_id: uuid.UUID,
        widget_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> dict | None:
        """Return data for a widget based on its type and config."""
        dashboard = await self.get_dashboard(dashboard_id, user_id)
        if not dashboard:
            return None
        result = await self.db.execute(
            select(DashboardWidget).where(
                DashboardWidget.id == widget_id,
                DashboardWidget.dashboard_id == dashboard_id,
            )
        )
        widget = result.scalar_one_or_none()
        if not widget:
            return None

        config = {}
        if widget.config:
            try:
                config = json.loads(widget.config)
            except (json.JSONDecodeError, TypeError):
                config = {}

        # Return widget metadata with placeholder data
        return {
            "widget_id": str(widget.id),
            "widget_type": widget.widget_type,
            "title": widget.title,
            "data": config.get("data", {}),
        }
