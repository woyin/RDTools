"""Project-scoped dependency graph rules for work item links."""

from __future__ import annotations

import uuid
from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.orm import aliased
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.work_item import WorkItem, WorkItemLink


class WorkItemLinkConflict(ValueError):
    """A link would duplicate an existing relation or create a cycle."""


class WorkItemLinkScopeError(ValueError):
    """Dependencies are limited to two items in the same project."""


async def create_work_item_link(
    db: AsyncSession,
    source_item: WorkItem,
    target_item: WorkItem,
    requested_type: str,
) -> WorkItemLink:
    """Create one link, serializing graph edits on the owning project row.

    ``blocked_by`` is accepted as a caller-oriented expression and stored as
    the canonical ``source blocks target`` edge. Other relation types retain
    their requested direction and do not participate in cycle detection.
    """
    if source_item.id == target_item.id:
        raise WorkItemLinkScopeError("事项不能与自身建立关联")
    if (
        source_item.project_id is None
        or target_item.project_id is None
        or source_item.project_id != target_item.project_id
    ):
        raise WorkItemLinkScopeError("事项依赖仅支持同一项目内的事项")

    project_id = source_item.project_id
    # PostgreSQL row locks serialize all graph mutations for one project.
    # A second writer will read the committed edge set after acquiring this.
    project = await db.scalar(
        select(Project).where(Project.id == project_id).with_for_update()
    )
    if project is None:
        raise WorkItemLinkScopeError("项目不存在")

    source_id, target_id = source_item.id, target_item.id
    link_type = requested_type
    if requested_type == "blocked_by":
        source_id, target_id = target_id, source_id
        link_type = "blocks"

    if link_type == "blocks":
        link_target = aliased(WorkItem)
        existing = (
            await db.execute(
                select(WorkItemLink)
                .join(WorkItem, WorkItem.id == WorkItemLink.source_id)
                .join(link_target, link_target.id == WorkItemLink.target_id)
                .where(
                    WorkItem.project_id == project_id,
                    link_target.project_id == project_id,
                    WorkItemLink.link_type.in_(("blocks", "blocked_by")),
                )
            )
        ).scalars().all()
        adjacency: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        for link in existing:
            edge = (
                (link.source_id, link.target_id)
                if link.link_type == "blocks"
                else (link.target_id, link.source_id)
            )
            adjacency[edge[0]].add(edge[1])
        if target_id in adjacency.get(source_id, set()):
            raise WorkItemLinkConflict("该阻塞关系已存在")
        if _has_path(adjacency, target_id, source_id):
            raise WorkItemLinkConflict("该阻塞关系会形成循环依赖")
    else:
        pair = {source_id, target_id}
        existing = (
            await db.execute(
                select(WorkItemLink).where(
                    WorkItemLink.link_type == link_type,
                    WorkItemLink.source_id.in_(pair),
                    WorkItemLink.target_id.in_(pair),
                )
            )
        ).scalars().all()
        if any({link.source_id, link.target_id} == pair for link in existing):
            raise WorkItemLinkConflict("该关联已存在")

    link = WorkItemLink(
        source_id=source_id,
        target_id=target_id,
        link_type=link_type,
    )
    db.add(link)
    await db.flush()
    await db.refresh(link)
    return link


def _has_path(
    adjacency: dict[uuid.UUID, set[uuid.UUID]], start: uuid.UUID, destination: uuid.UUID
) -> bool:
    pending = deque([start])
    visited: set[uuid.UUID] = set()
    while pending:
        node = pending.popleft()
        if node == destination:
            return True
        if node in visited:
            continue
        visited.add(node)
        pending.extend(adjacency.get(node, ()))
    return False
