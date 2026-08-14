"""Components router: CRUD for project components and work item linkage."""

import uuid
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import delete, func, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.components.schemas import (
    ComponentCreate,
    ComponentResponse,
    ComponentUpdate,
    WorkItemComponentAdd,
    WorkItemComponentResponse,
)
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission, get_project_role
from app.models.component import Component, WorkItemComponent
from app.models.work_item import WorkItem
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/components", tags=["components"])


def _to_response(c: Component, count: int = 0) -> ComponentResponse:
    return ComponentResponse(
        id=c.id,
        project_id=c.project_id,
        name=c.name,
        description=c.description,
        lead_id=c.lead_id,
        lead_name=(c.lead.full_name or c.lead.username) if c.lead else None,
        work_item_count=count,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


@router.get("/projects/{project_id}", response_model=list[ComponentResponse])
async def list_components(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all components for a project."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(Component).where(Component.project_id == project_id).order_by(Component.name)
    )
    components = result.scalars().all()

    # Get work item counts per component
    counts_result = await db.execute(
        select(WorkItemComponent.component_id, func.count(WorkItemComponent.id))
        .where(WorkItemComponent.component_id.in_([c.id for c in components]))
        .group_by(WorkItemComponent.component_id)
    )
    counts: dict[uuid.UUID, int] = {
        component_id: int(count)
        for component_id, count in counts_result.all()
    }

    return [_to_response(c, counts.get(c.id, 0)) for c in components]


@router.post(
    "/projects/{project_id}",
    response_model=ComponentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_component(
    project_id: uuid.UUID,
    data: ComponentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new component in a project."""
    role = await get_project_role(db, current_user, project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    component = Component(
        project_id=project_id,
        name=data.name,
        description=data.description,
        lead_id=data.lead_id,
    )
    db.add(component)
    await db.flush()
    await db.refresh(component)
    return _to_response(component)


@router.get("/{component_id}", response_model=ComponentResponse)
async def get_component(
    component_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single component by ID."""
    result = await db.execute(select(Component).where(Component.id == component_id))
    component = result.scalar_one_or_none()
    if not component:
        raise HTTPException(status_code=404, detail="组件不存在")
    await ensure_project_permission(
        db, current_user, component.project_id, PermissionResource.projects, PermissionAction.view
    )

    count_result = await db.execute(
        select(func.count(WorkItemComponent.id)).where(
            WorkItemComponent.component_id == component_id
        )
    )
    count = count_result.scalar_one()
    return _to_response(component, count)


@router.put("/{component_id}", response_model=ComponentResponse)
async def update_component(
    component_id: uuid.UUID,
    data: ComponentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a component."""
    result = await db.execute(select(Component).where(Component.id == component_id))
    component = result.scalar_one_or_none()
    if not component:
        raise HTTPException(status_code=404, detail="组件不存在")

    role = await get_project_role(db, current_user, component.project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    if data.name is not None:
        component.name = data.name
    if data.description is not None:
        component.description = data.description
    if data.lead_id is not None:
        component.lead_id = data.lead_id

    await db.flush()
    await db.refresh(component)

    count_result = await db.execute(
        select(func.count(WorkItemComponent.id)).where(
            WorkItemComponent.component_id == component_id
        )
    )
    count = count_result.scalar_one()
    return _to_response(component, count)


@router.delete("/{component_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_component(
    component_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a component (and its work item links)."""
    result = await db.execute(select(Component).where(Component.id == component_id))
    component = result.scalar_one_or_none()
    if not component:
        raise HTTPException(status_code=404, detail="组件不存在")

    role = await get_project_role(db, current_user, component.project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    await db.execute(
        delete(WorkItemComponent).where(WorkItemComponent.component_id == component_id)
    )
    await db.delete(component)
    await db.flush()


# ---------- Work Item <-> Component linkage ----------


@router.get(
    "/work-items/{work_item_id}",
    response_model=list[WorkItemComponentResponse],
)
async def list_work_item_components(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List components linked to a work item."""
    wi = await db.get(WorkItem, work_item_id)
    if not wi:
        raise HTTPException(status_code=404, detail="工作项不存在")
    await ensure_project_permission(
        db, current_user, wi.project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(WorkItemComponent).where(WorkItemComponent.work_item_id == work_item_id)
    )
    links = result.scalars().all()
    return [
        WorkItemComponentResponse(
            id=lnk.id,
            work_item_id=lnk.work_item_id,
            component_id=lnk.component_id,
            component_name=lnk.component.name if lnk.component else None,
        )
        for lnk in links
    ]


@router.post(
    "/work-items/{work_item_id}",
    response_model=WorkItemComponentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_work_item_component(
    work_item_id: uuid.UUID,
    data: WorkItemComponentAdd,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a component to a work item."""
    # Check component exists and user has permission on its project
    comp_result = await db.execute(
        select(Component).where(Component.id == data.component_id)
    )
    component = comp_result.scalar_one_or_none()
    if not component:
        raise HTTPException(status_code=404, detail="组件不存在")
    await ensure_project_permission(
        db, current_user, component.project_id, PermissionResource.projects, PermissionAction.edit
    )

    # Check not already linked
    existing = await db.execute(
        select(WorkItemComponent).where(
            WorkItemComponent.work_item_id == work_item_id,
            WorkItemComponent.component_id == data.component_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="工作项已关联此组件")

    link = WorkItemComponent(work_item_id=work_item_id, component_id=data.component_id)
    db.add(link)
    await db.flush()
    await db.refresh(link)
    return WorkItemComponentResponse(
        id=link.id,
        work_item_id=link.work_item_id,
        component_id=link.component_id,
        component_name=component.name,
    )


@router.delete(
    "/work-items/{work_item_id}/{component_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_work_item_component(
    work_item_id: uuid.UUID,
    component_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a component from a work item."""
    wi = await db.get(WorkItem, work_item_id)
    if not wi:
        raise HTTPException(status_code=404, detail="工作项不存在")
    await ensure_project_permission(
        db, current_user, wi.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = cast(CursorResult[Any], await db.execute(
        delete(WorkItemComponent).where(
            WorkItemComponent.work_item_id == work_item_id,
            WorkItemComponent.component_id == component_id,
        )
    ))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="工作项未关联此组件")
