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
        """Return live data for a widget based on its type and config.

        Supports all WidgetType values: chart_number, chart_line, chart_bar,
        chart_pie, chart_area, list_recent, chart_burndown, custom_query.
        """
        from datetime import datetime, timedelta

        from sqlalchemy import func, and_

        from app.core.observability.logging import get_logger
        from app.models.work_item import WorkItem

        logger = get_logger("app.dashboards.widget_data")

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

        widget_type = widget.widget_type
        project_id = dashboard.project_id
        if not project_id:
            return {
                "widget_id": str(widget.id),
                "widget_type": widget.widget_type,
                "title": widget.title,
                "data": {"error": "Project scope is required for live widget data"},
            }

        # Dashboard project is authoritative; widget config cannot widen scope.
        filters = [WorkItem.project_id == project_id]

        data: dict = {}

        try:
            if widget_type == "chart_number":
                status_filter = config.get("status")
                query = select(func.count(WorkItem.id))
                if filters:
                    query = query.where(and_(*filters))
                if status_filter:
                    query = query.where(WorkItem.status == status_filter)
                count = (await self.db.execute(query)).scalar() or 0
                data = {"value": count, "label": config.get("label", "Total")}

            elif widget_type in ("chart_line", "chart_area"):
                days = config.get("days", 30)
                start_date = datetime.now() - timedelta(days=days)
                query = select(
                    func.date(WorkItem.created_at).label("date"),
                    func.count(WorkItem.id).label("count"),
                ).where(
                    and_(WorkItem.created_at >= start_date, *filters)
                ).group_by(
                    func.date(WorkItem.created_at)
                ).order_by(
                    func.date(WorkItem.created_at)
                )
                rows = (await self.db.execute(query)).all()
                data = {"series": [{"date": str(r.date), "value": r.count} for r in rows]}

            elif widget_type == "chart_bar":
                group_by = config.get("group_by", "status")
                col = WorkItem.type if group_by == "type" else WorkItem.status
                query = select(
                    col, func.count(WorkItem.id).label("count"),
                ).where(
                    and_(*filters) if filters else True
                ).group_by(col)
                rows = (await self.db.execute(query)).all()
                data = {"categories": [{"name": str(r[0]), "value": r.count} for r in rows]}

            elif widget_type == "chart_pie":
                group_by = config.get("group_by", "status")
                col = WorkItem.priority if group_by == "priority" else WorkItem.status
                query = select(
                    col, func.count(WorkItem.id).label("count"),
                ).where(
                    and_(*filters) if filters else True
                ).group_by(col)
                rows = (await self.db.execute(query)).all()
                data = {"slices": [{"label": str(r[0]), "value": r.count} for r in rows]}

            elif widget_type == "list_recent":
                limit = config.get("limit", 10)
                query = select(WorkItem).where(
                    and_(*filters) if filters else True
                ).order_by(
                    WorkItem.updated_at.desc()
                ).limit(limit)
                items = (await self.db.execute(query)).scalars().all()
                data = {
                    "items": [
                        {
                            "id": str(item.id),
                            "title": item.title,
                            "status": item.status,
                            "type": item.type,
                            "priority": item.priority,
                            "updated_at": item.updated_at.isoformat() if item.updated_at else None,
                        }
                        for item in items
                    ]
                }

            elif widget_type == "chart_burndown":
                # Compute completion progress from work items
                total_q = select(func.count(WorkItem.id))
                done_q = select(func.count(WorkItem.id)).where(
                    WorkItem.status.in_(["done", "closed"])
                )
                if filters:
                    total_q = total_q.where(and_(*filters))
                    done_q = done_q.where(and_(*filters))
                total = (await self.db.execute(total_q)).scalar() or 0
                done = (await self.db.execute(done_q)).scalar() or 0
                data = {
                    "total_items": total,
                    "completed_items": done,
                    "remaining_items": total - done,
                    "completion_percentage": round(done / total * 100, 1) if total else 0,
                }

            elif widget_type == "custom_query":
                template = config.get("template")
                if template == "items_by_priority":
                    query = select(
                        WorkItem.priority, func.count(WorkItem.id).label("count"),
                    ).where(
                        and_(*filters) if filters else True
                    ).group_by(WorkItem.priority)
                    rows = (await self.db.execute(query)).all()
                    data = {"results": [{"priority": str(r[0]), "count": r.count} for r in rows]}
                else:
                    data = {"error": f"Unknown template: {template}"}

            else:
                data = config.get("data", {})

        except Exception as exc:
            logger.error(
                "Widget data query failed: %s",
                exc,
                extra={"widget_id": str(widget_id), "widget_type": widget_type},
            )
            data = {"error": f"Failed to fetch widget data: {exc}"}

        return {
            "widget_id": str(widget.id),
            "widget_type": widget.widget_type,
            "title": widget.title,
            "data": data,
        }
