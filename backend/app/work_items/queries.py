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

from app.models.label import Label
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserRole
from app.models.work_item import WorkItem
from app.work_items.schemas import WorkItemResponse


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
    if user.role != UserRole.admin.value:
        visible_projects = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        owned_projects = select(Project.id).where(Project.owner_id == user.id)
        query = query.where(
            or_(
                WorkItem.reporter_id == user.id,
                WorkItem.project_id.in_(visible_projects),
                WorkItem.project_id.in_(owned_projects),
            )
        )
    if portfolio_id:
        query = query.where(WorkItem.portfolio_id == portfolio_id)
    if team_id:
        query = query.where(WorkItem.team_id == team_id)
    if project_id:
        query = query.where(WorkItem.project_id == project_id)
    if status_filter:
        query = query.where(WorkItem.status == status_filter)
    if type_filter:
        query = query.where(WorkItem.type == type_filter)
    if owner_id:
        query = query.where(WorkItem.owner_id == owner_id)
    # JR-M03: label filter matches items carrying ANY of the given labels
    # (case-insensitive, project-scoped label names).
    if label_filter:
        names = {name.strip().lower() for name in label_filter if name.strip()}
        if names:
            query = query.where(
                WorkItem.labels.any(Label.name_lower.in_(names))
            )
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
