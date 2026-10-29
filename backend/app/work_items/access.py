"""Governed read access and owner/association rules for Work Items.

One module answers every "may this identity see or use this work item, and
are this owner/association acceptable" question, so the Web router, MCP
tools, and agent tools cannot drift apart. Project membership (via
``ensure_project_permission``) and API-key scopes intersect: neither alone
grants access. Work items without a project keep their existing rule
(visible to admins and their reporter only).
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.sql import Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.execution_context import (
    ExecutionContext,
    ExecutionScopes,
    get_execution_context,
)
from app.core.permissions import ensure_project_permission, get_project_role
from app.models.permission import PermissionAction, PermissionResource
from app.models.milestone import Milestone
from app.models.portfolio import Portfolio
from app.models.project import Project
from app.models.team import ProjectTeam, Team
from app.models.user import User, UserKind, UserRole
from app.models.work_item import WorkItem
from app.work_items.queries import list_work_items_query


class WorkItemPrincipal:
    """An authenticated identity plus its optional API-key scope limits."""

    def __init__(self, user: User, scopes: ExecutionScopes | None = None):
        self.user = user
        self.scopes = scopes if scopes is not None else ExecutionScopes.unrestricted()

    @classmethod
    def from_request(
        cls, user: User, context: ExecutionContext | None = None
    ) -> "WorkItemPrincipal":
        resolved = context if context is not None else get_execution_context()
        scopes = resolved.scopes if resolved is not None else None
        return cls(user=user, scopes=scopes)

    def _is_admin(self) -> bool:
        return self.user.role == UserRole.admin.value

    def _ensure_scope_allows_project(self, project_id: uuid.UUID | None) -> None:
        if project_id is None or not self.scopes.restricts_projects():
            return
        if str(project_id) not in self.scopes.projects:
            raise HTTPException(
                status_code=403,
                detail="凭据 scope 不包含该项目",
            )


async def ensure_work_item_access(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    action: PermissionAction = PermissionAction.view,
) -> None:
    """Ensure the principal may perform ``action`` on an existing work item."""
    if work_item.project_id:
        principal._ensure_scope_allows_project(work_item.project_id)
        await ensure_project_permission(
            db,
            principal.user,
            work_item.project_id,
            PermissionResource.work_items,
            action,
        )
    elif principal._is_admin() or work_item.reporter_id == principal.user.id:
        # No-project items keep their existing rule: admin or reporter only.
        return
    else:
        raise HTTPException(status_code=403, detail="无权访问该事项")


async def get_visible_work_item(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
    action: PermissionAction = PermissionAction.view,
) -> WorkItem:
    """Load one work item by id and authorize the principal for ``action``."""
    work_item = await db.get(WorkItem, work_item_id)
    if work_item is None:
        raise HTTPException(status_code=404, detail="事项不存在")
    await ensure_work_item_access(db, principal, work_item, action)
    return work_item


def visible_work_items_query(
    principal: WorkItemPrincipal,
    *,
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    type_filter: str | None = None,
    owner_id: uuid.UUID | None = None,
    label_filter: list[str] | None = None,
    limit: int | None = 100,
) -> Select:
    """Visible-items query: membership, then scope, then explicit filters.

    Scope restriction is applied as part of the WHERE clause so callers can
    only paginate the visible set — filtering never happens after LIMIT.
    ``limit=None`` keeps the query unbounded (for total-count queries over
    the same visible set).
    """
    query = list_work_items_query(
        principal.user,
        portfolio_id=portfolio_id,
        team_id=team_id,
        project_id=project_id,
        status_filter=status_filter,
        type_filter=type_filter,
        owner_id=owner_id,
        label_filter=label_filter,
        limit=limit,
    )
    if principal.scopes.restricts_projects():
        query = query.where(
            or_(
                WorkItem.project_id.is_(None),
                WorkItem.project_id.in_(principal.scopes.projects),
            )
        )
    return query


async def ensure_work_item_owner(
    db: AsyncSession,
    owner_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
) -> None:
    """Validate an owner assignment: existing, active, human, project member.

    Agents may only execute work, never own it. For project items the owner
    must additionally hold a role (membership or ownership) on that project;
    global admins qualify through ``get_project_role``.
    """
    if owner_id is None:
        return
    owner = await db.get(User, owner_id)
    if owner is None:
        raise HTTPException(status_code=400, detail="事项责任人不存在")
    if not owner.is_active:
        raise HTTPException(status_code=400, detail="事项责任人已被禁用")
    if owner.user_kind == UserKind.agent.value:
        raise HTTPException(status_code=400, detail="事项责任人必须是人类成员")
    if project_id is not None:
        role = await get_project_role(db, owner, project_id)
        if role is None:
            raise HTTPException(
                status_code=400, detail="事项责任人必须是该项目成员"
            )


async def _ensure_parent_in_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    parent_id: uuid.UUID | None,
    work_item_id: uuid.UUID | None,
) -> None:
    """A parent must exist, must not be the item itself, and must share its project."""
    if parent_id is None:
        return
    if work_item_id is not None and parent_id == work_item_id:
        raise HTTPException(status_code=422, detail="父事项不能是事项自身")
    parent = await db.get(WorkItem, parent_id)
    if parent is None:
        raise HTTPException(status_code=422, detail="父事项不存在")
    if parent.project_id != project_id:
        raise HTTPException(status_code=422, detail="父事项与事项不属于同一项目")


async def _ensure_milestone_in_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    milestone_id: uuid.UUID | None,
) -> None:
    """A linked milestone must exist and belong to the item's project."""
    if milestone_id is None:
        return
    milestone = await db.get(Milestone, milestone_id)
    if milestone is None:
        raise HTTPException(status_code=422, detail="关联里程碑不存在")
    if milestone.project_id != project_id:
        raise HTTPException(status_code=422, detail="里程碑与事项不属于同一项目")


async def _ensure_team_links_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
) -> None:
    """A team must exist and, for project items, be linked to that project."""
    if team_id is None:
        return
    team = await db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=422, detail="所属团队不存在")
    if project_id is not None:
        link = await db.execute(
            select(ProjectTeam).where(
                ProjectTeam.project_id == project_id,
                ProjectTeam.team_id == team_id,
            )
        )
        if link.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=422, detail="所属团队未关联该项目"
            )


async def _ensure_portfolio_contains_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    portfolio_id: uuid.UUID | None,
) -> None:
    """A portfolio must exist and, for project items, contain that project."""
    if portfolio_id is None:
        return
    portfolio = await db.get(Portfolio, portfolio_id)
    if portfolio is None:
        raise HTTPException(status_code=422, detail="所属项目集不存在")
    if project_id is not None:
        project = await db.get(Project, project_id)
        if project is None or project.portfolio_id != portfolio_id:
            raise HTTPException(
                status_code=422, detail="所属项目集与事项项目不一致"
            )


async def ensure_work_item_associations(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
    milestone_id: uuid.UUID | None = None,
    work_item_id: uuid.UUID | None = None,
) -> None:
    """Reject cross-project parent/team/portfolio combinations.

    A work item assigned to a project may only hang off a parent in the same
    project, a team linked to that project, and the portfolio that contains
    the project. With no project, the referenced objects must not belong to
    one either.
    """
    await _ensure_parent_in_project(
        db,
        project_id=project_id,
        parent_id=parent_id,
        work_item_id=work_item_id,
    )
    await _ensure_milestone_in_project(
        db, project_id=project_id, milestone_id=milestone_id
    )
    await _ensure_team_links_project(db, project_id=project_id, team_id=team_id)
    await _ensure_portfolio_contains_project(
        db, project_id=project_id, portfolio_id=portfolio_id
    )
