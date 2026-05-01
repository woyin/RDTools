"""Permission helpers for portfolio, team, and project contexts."""

from __future__ import annotations

import enum
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.team import ProjectMember, TeamMember, TeamRole
from app.models.user import User, UserRole


class ContextAction(str, enum.Enum):
    view = "view"
    create = "create"
    edit = "edit"
    delete = "delete"
    administer = "administer"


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
