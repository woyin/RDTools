"""Value realization map API routes."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem
from app.value_maps.schemas import ValueMapResponse
from app.value_maps.service import build_value_map

router = APIRouter(prefix="/value-map", tags=["价值实现地图"])


@router.get("/projects/{project_id}", response_model=ValueMapResponse)
async def get_project_value_map(
    project_id: uuid.UUID,
    outcome: str | None = Query(None, description="只展示指定价值目标"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    project_result = await db.execute(select(Project.id).where(Project.id == project_id))
    if project_result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    result = await db.execute(
        select(WorkItem)
        .where(WorkItem.project_id == project_id)
        .order_by(WorkItem.created_at.asc())
    )
    requirement_result = await db.execute(
        select(Requirement).where(Requirement.project_id == project_id)
    )
    return build_value_map(
        project_id,
        list(result.scalars().all()),
        outcome_filter=outcome,
        requirements=list(requirement_result.scalars().all()),
    )
