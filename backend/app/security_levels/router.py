"""Security Levels router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.core.permissions import get_project_role
from app.models.security_level import SecurityLevel, WorkItemSecurityLevel
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.security_levels.schemas import (
    SecurityLevelCreate,
    SecurityLevelResponse,
    SecurityLevelUpdate,
    WorkItemSecuritySet,
)

router = APIRouter(prefix="/security-levels", tags=["security-levels"])


@router.get("/projects/{project_id}", response_model=list[SecurityLevelResponse])
async def list_security_levels(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all security levels for a project."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(SecurityLevel)
        .where(SecurityLevel.project_id == project_id)
        .order_by(SecurityLevel.name)
    )
    return [SecurityLevelResponse.model_validate(sl) for sl in result.scalars().all()]


@router.post(
    "/projects/{project_id}",
    response_model=SecurityLevelResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_security_level(
    project_id: uuid.UUID,
    data: SecurityLevelCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a security level."""
    role = await get_project_role(db, current_user, project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    sl = SecurityLevel(
        project_id=project_id,
        name=data.name,
        description=data.description,
        allowed_roles=data.allowed_roles,
    )
    db.add(sl)
    await db.flush()
    await db.refresh(sl)
    return SecurityLevelResponse.model_validate(sl)


@router.put("/{level_id}", response_model=SecurityLevelResponse)
async def update_security_level(
    level_id: uuid.UUID,
    data: SecurityLevelUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a security level."""
    result = await db.execute(
        select(SecurityLevel).where(SecurityLevel.id == level_id)
    )
    sl = result.scalar_one_or_none()
    if not sl:
        raise HTTPException(status_code=404, detail="安全级别不存在")

    role = await get_project_role(db, current_user, sl.project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    if data.name is not None:
        sl.name = data.name
    if data.description is not None:
        sl.description = data.description
    if data.allowed_roles is not None:
        sl.allowed_roles = data.allowed_roles

    await db.flush()
    await db.refresh(sl)
    return SecurityLevelResponse.model_validate(sl)


@router.delete("/{level_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_security_level(
    level_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a security level."""
    result = await db.execute(
        select(SecurityLevel).where(SecurityLevel.id == level_id)
    )
    sl = result.scalar_one_or_none()
    if not sl:
        raise HTTPException(status_code=404, detail="安全级别不存在")

    role = await get_project_role(db, current_user, sl.project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    # Remove all work item links
    await db.execute(
        delete(WorkItemSecurityLevel).where(
            WorkItemSecurityLevel.security_level_id == level_id
        )
    )
    await db.delete(sl)
    await db.flush()


# ---------- Work Item Security Level assignment ----------


@router.get(
    "/work-items/{work_item_id}",
    response_model=SecurityLevelResponse | None,
)
async def get_work_item_security(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get security level of a work item."""
    result = await db.execute(
        select(WorkItemSecurityLevel).where(
            WorkItemSecurityLevel.work_item_id == work_item_id
        )
    )
    link = result.scalar_one_or_none()
    if not link:
        return None
    return SecurityLevelResponse.model_validate(link.security_level)


@router.put(
    "/work-items/{work_item_id}",
    response_model=SecurityLevelResponse | None,
)
async def set_work_item_security(
    work_item_id: uuid.UUID,
    data: WorkItemSecuritySet,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set or remove security level on a work item."""
    # Remove existing
    await db.execute(
        delete(WorkItemSecurityLevel).where(
            WorkItemSecurityLevel.work_item_id == work_item_id
        )
    )

    if data.security_level_id is None:
        await db.flush()
        return None

    # Verify level exists
    sl_result = await db.execute(
        select(SecurityLevel).where(SecurityLevel.id == data.security_level_id)
    )
    sl = sl_result.scalar_one_or_none()
    if not sl:
        raise HTTPException(status_code=404, detail="安全级别不存在")

    link = WorkItemSecurityLevel(
        work_item_id=work_item_id,
        security_level_id=data.security_level_id,
    )
    db.add(link)
    await db.flush()
    return SecurityLevelResponse.model_validate(sl)
