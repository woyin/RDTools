"""Permission management router."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission, invalidate_permission_cache
from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.team import MemberRole
from app.models.user import User
from app.permissions.schemas import (
    PermissionMatrixResponse,
    RolePermissionCreate,
    RolePermissionResponse,
    RolePermissionUpdate,
)

router = APIRouter(prefix="/permissions", tags=["权限管理"])

DEFAULT_ROLES = [role.value for role in MemberRole]
DEFAULT_RESOURCES = [resource.value for resource in PermissionResource]
DEFAULT_ACTIONS = [action.value for action in PermissionAction]


def _default_allowed(role: str, resource: str, action: str) -> bool:
    if role == MemberRole.owner.value:
        return True
    if role == MemberRole.admin.value:
        return action != PermissionAction.administer.value or resource != PermissionResource.settings.value
    if role == MemberRole.member.value:
        return action in {
            PermissionAction.view.value,
            PermissionAction.create.value,
            PermissionAction.edit.value,
        } and resource not in {PermissionResource.settings.value, PermissionResource.approvals.value}
    return action == PermissionAction.view.value and resource != PermissionResource.settings.value


async def _ensure_defaults(db: AsyncSession, project_id: uuid.UUID | None) -> None:
    result = await db.execute(
        select(RolePermission).where(RolePermission.project_id == project_id)
    )
    existing = {
        (item.role, item.resource, item.action)
        for item in result.scalars().all()
    }
    for role in DEFAULT_ROLES:
        for resource in DEFAULT_RESOURCES:
            for action in DEFAULT_ACTIONS:
                key = (role, resource, action)
                if key in existing:
                    continue
                db.add(
                    RolePermission(
                        project_id=project_id,
                        role=role,
                        resource=resource,
                        action=action,
                        allowed=_default_allowed(role, resource, action),
                    )
                )
    await db.flush()


@router.get("/matrix", response_model=PermissionMatrixResponse)
async def get_permission_matrix(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _ensure_defaults(db, project_id)
    result = await db.execute(
        select(RolePermission)
        .where(RolePermission.project_id == project_id)
        .order_by(RolePermission.role, RolePermission.resource, RolePermission.action)
    )
    return {
        "project_id": project_id,
        "roles": DEFAULT_ROLES,
        "resources": DEFAULT_RESOURCES,
        "actions": DEFAULT_ACTIONS,
        "permissions": result.scalars().all(),
    }


@router.post("/", response_model=RolePermissionResponse)
async def upsert_permission(
    data: RolePermissionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.settings,
        PermissionAction.administer,
    )
    result = await db.execute(
        select(RolePermission).where(
            RolePermission.project_id == data.project_id,
            RolePermission.role == data.role,
            RolePermission.resource == data.resource.value,
            RolePermission.action == data.action.value,
        )
    )
    permission = result.scalar_one_or_none()
    if permission:
        permission.allowed = data.allowed
    else:
        permission = RolePermission(**data.model_dump())
        db.add(permission)
    await db.flush()
    await db.refresh(permission)
    invalidate_permission_cache(db)
    return permission


@router.put("/{permission_id}", response_model=RolePermissionResponse)
async def update_permission(
    permission_id: uuid.UUID,
    data: RolePermissionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(RolePermission).where(RolePermission.id == permission_id)
    )
    permission = result.scalar_one()
    await ensure_project_permission(
        db,
        current_user,
        permission.project_id,
        PermissionResource.settings,
        PermissionAction.administer,
    )
    permission.allowed = data.allowed
    await db.flush()
    await db.refresh(permission)
    invalidate_permission_cache(db)
    return permission
