"""Permission management router."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission, invalidate_permission_cache
from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.team import MemberRole
from app.models.user import User, UserRole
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


#: Cells that were never stored keep this fixed timestamp so the same read
#: always returns the same bytes (the matrix is a snapshot, not a record).
_MATRIX_EPOCH = datetime(1970, 1, 1)


def _default_cell(
    project_id: uuid.UUID | None, role: str, resource: str, action: str
) -> dict:
    """Synthesise one matrix cell without writing a role_permissions row.

    The id is stable (uuid5 over the cell address), so a client can read the
    matrix twice and use the same id, and so the Go candidate can rebuild the
    identical payload.
    """
    scope = str(project_id) if project_id else "global"
    return {
        "id": uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"rdtools-permission:{scope}:{role}:{resource}:{action}",
        ),
        "project_id": project_id,
        "role": role,
        "resource": resource,
        "action": action,
        "allowed": _default_allowed(role, resource, action),
        "created_at": _MATRIX_EPOCH,
        "updated_at": _MATRIX_EPOCH,
    }


@router.get("/matrix", response_model=PermissionMatrixResponse)
async def get_permission_matrix(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id is None:
        # The global matrix spans every project, so only a global admin sees it.
        if current_user.role != UserRole.admin.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅管理员可查看全局权限矩阵",
            )
    else:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.settings,
            PermissionAction.administer,
        )
    result = await db.execute(
        select(RolePermission).where(RolePermission.project_id == project_id)
    )
    stored = {
        (item.role, item.resource, item.action): item
        for item in result.scalars().all()
    }
    cells = [
        stored.get((role, resource, action))
        or _default_cell(project_id, role, resource, action)
        for role in sorted(DEFAULT_ROLES)
        for resource in sorted(DEFAULT_RESOURCES)
        for action in sorted(DEFAULT_ACTIONS)
    ]
    return {
        "project_id": project_id,
        "roles": DEFAULT_ROLES,
        "resources": DEFAULT_RESOURCES,
        "actions": DEFAULT_ACTIONS,
        "permissions": cells,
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
    permission = result.scalar_one_or_none()
    if permission is None:
        raise HTTPException(status_code=404, detail="权限记录不存在")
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
