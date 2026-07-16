"""Dashboards router: CRUD for dashboards and widgets."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.dashboards.schemas import (
    DashboardCreate,
    DashboardResponse,
    DashboardUpdate,
    DashboardWidgetCreate,
    DashboardWidgetResponse,
    DashboardWidgetUpdate,
    WidgetDataResponse,
)
from app.dashboards.service import DashboardService

router = APIRouter(prefix="/dashboards", tags=["仪表盘"])


@router.post("/", response_model=DashboardResponse, status_code=status.HTTP_201_CREATED)
async def create_dashboard(
    data: DashboardCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.dashboards, PermissionAction.create,
        )
    svc = DashboardService(db)
    return await svc.create_dashboard(data, current_user.id)


@router.get("/", response_model=list[DashboardResponse])
async def list_dashboards(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, current_user, project_id,
            PermissionResource.dashboards, PermissionAction.view,
        )
    svc = DashboardService(db)
    return await svc.list_dashboards(current_user.id, project_id)


@router.get("/{dashboard_id}", response_model=DashboardResponse)
async def get_dashboard(
    dashboard_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    dashboard = await svc.get_dashboard(dashboard_id, current_user.id)
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    return dashboard


@router.put("/{dashboard_id}", response_model=DashboardResponse)
async def update_dashboard(
    dashboard_id: uuid.UUID,
    data: DashboardUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    dashboard = await svc.update_dashboard(dashboard_id, data, current_user.id)
    if not dashboard:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    return dashboard


@router.delete("/{dashboard_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard(
    dashboard_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    deleted = await svc.delete_dashboard(dashboard_id, current_user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="仪表盘不存在")


@router.post(
    "/{dashboard_id}/widgets",
    response_model=DashboardWidgetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_widget(
    dashboard_id: uuid.UUID,
    data: DashboardWidgetCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    widget = await svc.add_widget(dashboard_id, data, current_user.id)
    if not widget:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    return widget


@router.get("/{dashboard_id}/widgets", response_model=list[DashboardWidgetResponse])
async def list_widgets(
    dashboard_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    widgets = await svc.list_widgets(dashboard_id, current_user.id)
    if widgets is None:
        raise HTTPException(status_code=404, detail="仪表盘不存在")
    return widgets


@router.put(
    "/{dashboard_id}/widgets/{widget_id}",
    response_model=DashboardWidgetResponse,
)
async def update_widget(
    dashboard_id: uuid.UUID,
    widget_id: uuid.UUID,
    data: DashboardWidgetUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    widget = await svc.update_widget(dashboard_id, widget_id, data, current_user.id)
    if not widget:
        raise HTTPException(status_code=404, detail="组件不存在")
    return widget


@router.delete(
    "/{dashboard_id}/widgets/{widget_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_widget(
    dashboard_id: uuid.UUID,
    widget_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    deleted = await svc.delete_widget(dashboard_id, widget_id, current_user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="组件不存在")


@router.get(
    "/{dashboard_id}/widgets/{widget_id}/data",
    response_model=WidgetDataResponse,
)
async def get_widget_data(
    dashboard_id: uuid.UUID,
    widget_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = DashboardService(db)
    data = await svc.get_widget_data(dashboard_id, widget_id, current_user.id)
    if not data:
        raise HTTPException(status_code=404, detail="组件不存在")
    return data
