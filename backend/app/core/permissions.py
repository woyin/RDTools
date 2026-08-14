"""Permission helpers for portfolio, team, and project contexts."""

from __future__ import annotations

import enum
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.project import Project
from app.models.team import MemberRole, ProjectMember, TeamMember, TeamRole
from app.models.user import User, UserRole


class ContextAction(str, enum.Enum):
    view = "view"
    create = "create"
    edit = "edit"
    delete = "delete"
    administer = "administer"


# Request-scoped memoization lives on the session (one session per request).
# Bulk endpoints re-check the same (user, project, resource, action) for
# every row; without this cache each check costs 2-3 extra queries.
_PERM_CACHE_KEY = "rdtools_permission_cache"


def _session_cache(db: AsyncSession) -> dict[tuple, object]:
    return db.info.setdefault(_PERM_CACHE_KEY, {})


def invalidate_permission_cache(db: AsyncSession) -> None:
    """Drop the cached permission verdicts after a permission write."""
    db.info.pop(_PERM_CACHE_KEY, None)


async def _member_role(
    db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID
) -> str | None:
    """Membership role only (no owner/admin shortcuts), cached per session."""
    cache = _session_cache(db)
    key = ("member", user_id, project_id)
    if key not in cache:
        result = await db.execute(
            select(ProjectMember.role).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        )
        cache[key] = result.scalar_one_or_none()
    return cache[key]  # type: ignore[return-value]


async def _is_project_owner(
    db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID
) -> bool:
    cache = _session_cache(db)
    key = ("owner", user_id, project_id)
    if key not in cache:
        result = await db.execute(
            select(Project.id).where(
                Project.id == project_id, Project.owner_id == user_id
            )
        )
        cache[key] = result.scalar_one_or_none() is not None
    return cache[key]  # type: ignore[return-value]


def context_role_allows(role: str, action: ContextAction) -> bool:
    if role == TeamRole.owner.value:
        return True
    if role == TeamRole.admin.value:
        return action in {
            ContextAction.view,
            ContextAction.create,
            ContextAction.edit,
            ContextAction.delete,
        }
    if role == TeamRole.member.value:
        return action in {ContextAction.view, ContextAction.create, ContextAction.edit}
    return action == ContextAction.view


async def get_context_role(
    db: AsyncSession,
    user: User,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
) -> str:
    if user.role == UserRole.admin.value:
        return TeamRole.owner.value
    if team_id:
        team_result = await db.execute(
            select(TeamMember).where(
                TeamMember.team_id == team_id,
                TeamMember.user_id == user.id,
            )
        )
        team_member = team_result.scalar_one_or_none()
        if team_member:
            return team_member.role
    if project_id:
        project_result = await db.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user.id,
            )
        )
        project_member = project_result.scalar_one_or_none()
        if project_member:
            return project_member.role
    return TeamRole.viewer.value


async def ensure_context_permission(
    db: AsyncSession,
    user: User,
    action: ContextAction,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
) -> None:
    role = await get_context_role(db, user, team_id=team_id, project_id=project_id)
    if context_role_allows(role, action):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="当前角色没有执行该操作的权限",
    )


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


async def get_project_role(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID | None,
) -> str | None:
    if user.role == UserRole.admin.value:
        return MemberRole.owner.value
    if not project_id:
        return None
    if await _is_project_owner(db, user.id, project_id):
        return MemberRole.owner.value
    return await _member_role(db, user.id, project_id)


async def ensure_project_permission(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID | None,
    resource: PermissionResource,
    action: PermissionAction,
    *,
    project: Project | None = None,
) -> None:
    """Ensure a project action is allowed.

    Callers that already loaded the project can pass it through ``project``;
    this avoids repeating the owner lookup on read/write endpoints while
    preserving the original lookup behavior for all other callers.
    """

    if project is not None:
        if user.role == UserRole.admin.value or project.owner_id == user.id:
            return
        role = None if project_id is None else await _member_role(db, user.id, project_id)
    else:
        role = await get_project_role(db, user, project_id)
    if role == MemberRole.owner.value:
        return
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前用户不是项目成员",
        )

    cache = _session_cache(db)
    verdict_key = ("allowed", role, project_id, resource.value, action.value)
    allowed = cache.get(verdict_key)
    if allowed is None:
        permission_result = await db.execute(
            select(RolePermission).where(
                RolePermission.project_id == project_id,
                RolePermission.role == role,
                RolePermission.resource == resource.value,
                RolePermission.action == action.value,
            )
        )
        permission = permission_result.scalar_one_or_none()
        allowed = (
            permission.allowed
            if permission
            else _default_allowed(role, resource.value, action.value)
        )
        cache[verdict_key] = allowed
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前角色没有执行该操作的权限",
        )
