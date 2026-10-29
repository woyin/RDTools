"""Read-side query builders for Work Items.

Keeping SQL construction outside the router makes the read paths easy to
exercise directly and keeps the HTTP layer focused on authorization and
serialization.
"""

from __future__ import annotations

import uuid

from sqlalchemy import String, cast, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select
from sqlalchemy.sql.elements import ColumnElement

from app.models.label import Label
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserRole
from app.models.work_item import WorkItem
from app.work_items.schemas import WorkItemResponse


def _visibility_conditions(user: User) -> list[ColumnElement[bool]]:
    """Membership visibility for non-admins; admins see every work item."""
    if user.role == UserRole.admin.value:
        return []
    visible_projects = select(ProjectMember.project_id).where(
        ProjectMember.user_id == user.id
    )
    owned_projects = select(Project.id).where(Project.owner_id == user.id)
    return [
        or_(
            WorkItem.reporter_id == user.id,
            WorkItem.project_id.in_(visible_projects),
            WorkItem.project_id.in_(owned_projects),
        )
    ]


def _column_filter_conditions(
    *,
    portfolio_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
    status_filter: str | None,
    type_filter: str | None,
    owner_id: uuid.UUID | None,
) -> list[ColumnElement[bool]]:
    """One equality condition per supplied scalar filter, in a fixed order."""
    conditions: list[ColumnElement[bool]] = []
    if portfolio_id:
        conditions.append(WorkItem.portfolio_id == portfolio_id)
    if team_id:
        conditions.append(WorkItem.team_id == team_id)
    if project_id:
        conditions.append(WorkItem.project_id == project_id)
    if status_filter:
        conditions.append(WorkItem.status == status_filter)
    if type_filter:
        conditions.append(WorkItem.type == type_filter)
    if owner_id:
        conditions.append(WorkItem.owner_id == owner_id)
    return conditions


def _label_filter_conditions(
    label_filter: list[str] | None,
) -> list[ColumnElement[bool]]:
    """JR-M03: match items carrying ANY of the given label names.

    Names are compared case-insensitively and are project-scoped.
    """
    if not label_filter:
        return []
    names = {name.strip().lower() for name in label_filter if name.strip()}
    if not names:
        return []
    return [WorkItem.labels.any(Label.name_lower.in_(names))]


def list_work_items_query(
    user: User,
    *,
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    type_filter: str | None = None,
    owner_id: uuid.UUID | None = None,
    label_filter: list[str] | None = None,
    limit: int | None = 100,
) -> Select[tuple[WorkItem]]:
    """Build the visible Work Item query with all filters applied.

    ``limit=None`` returns the unbounded visible set (count queries).
    """

    query = select(WorkItem)
    for condition in _visibility_conditions(user):
        query = query.where(condition)
    for condition in _column_filter_conditions(
        portfolio_id=portfolio_id,
        team_id=team_id,
        project_id=project_id,
        status_filter=status_filter,
        type_filter=type_filter,
        owner_id=owner_id,
    ):
        query = query.where(condition)
    for condition in _label_filter_conditions(label_filter):
        query = query.where(condition)
    query = query.order_by(WorkItem.created_at.desc())
    if limit is not None:
        query = query.limit(limit)
    return query


def tree_work_items_query(root_id: uuid.UUID) -> Select[tuple[WorkItem]]:
    """Build one recursive, cycle-safe query for a Work Item subtree.

    The recursive path is a comma-delimited list of IDs.  Before adding a
    child, the CTE checks whether that ID is already in the path, preserving
    the old BFS function's cycle protection without issuing one query per
    parent node.
    """

    path_fragment = literal(",") + cast(WorkItem.id, String) + literal(",")
    tree = (
        select(
            WorkItem.id.label("id"),
            WorkItem.parent_id.label("parent_id"),
            literal(0).label("depth"),
            path_fragment.label("path"),
        )
        .where(WorkItem.id == root_id)
        .cte("work_item_tree", recursive=True)
    )
    child_path_fragment = literal(",") + cast(WorkItem.id, String) + literal(",")
    tree = tree.union_all(
        select(
            WorkItem.id,
            WorkItem.parent_id,
            tree.c.depth + 1,
            tree.c.path + child_path_fragment,
        )
        .join(tree, WorkItem.parent_id == tree.c.id)
        .where(~tree.c.path.contains(child_path_fragment))
    )
    return (
        select(WorkItem)
        .join(tree, tree.c.id == WorkItem.id)
        .order_by(tree.c.depth, WorkItem.created_at, WorkItem.id)
    )


async def attach_sprint_info(
    db: AsyncSession,
    items: WorkItemResponse | list[WorkItemResponse],
) -> WorkItemResponse | list[WorkItemResponse]:
    """JR-M09: fill the sprint brief (planning/active membership) on
    serialized work item responses. A work item sits in at most one
    planning/active sprint, so the mapping is unambiguous."""
    from app.models.sprint import Sprint, SprintItem, SprintStatus
    from app.work_items.schemas import WorkItemSprintBrief

    single = isinstance(items, WorkItemResponse)
    responses = [items] if single else list(items)
    ids = [r.id for r in responses]
    if ids:
        rows = (
            await db.execute(
                select(
                    SprintItem.work_item_id,
                    Sprint.id,
                    Sprint.name,
                    Sprint.status,
                )
                .join(Sprint, Sprint.id == SprintItem.sprint_id)
                .where(
                    SprintItem.work_item_id.in_(ids),
                    Sprint.status.in_(
                        (SprintStatus.planning, SprintStatus.active)
                    ),
                )
            )
        ).all()
        by_wi = {
            wi_id: WorkItemSprintBrief(id=sid, name=name, status=status)
            for wi_id, sid, name, status in rows
        }
        for response in responses:
            response.sprint = by_wi.get(response.id)
    return items
