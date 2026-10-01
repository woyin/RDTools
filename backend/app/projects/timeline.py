"""Read the project timeline from canonical WorkItem and Milestone records."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.milestone import Milestone
from app.models.work_item import WorkItemLink
from app.projects.timeline_schemas import (
    ProjectTimelineResponse,
    TimelineDependency,
    TimelineItem,
    TimelineMilestoneBrief,
)
from app.work_items.access import WorkItemPrincipal, visible_work_items_query
from app.workflows.statuses import status_category_for


async def project_timeline(
    db: AsyncSession, project_id: uuid.UUID, user
) -> ProjectTimelineResponse:
    items = list(
        (
            await db.scalars(
                visible_work_items_query(
                    WorkItemPrincipal.from_request(user),
                    project_id=project_id,
                    limit=None,
                )
            )
        ).all()
    )
    milestones = list(
        (
            await db.scalars(
                select(Milestone)
                .where(Milestone.project_id == project_id)
                .order_by(Milestone.due_date, Milestone.name)
            )
        ).all()
    )
    milestone_by_id = {milestone.id: milestone for milestone in milestones}
    item_by_id = {item.id: item for item in items}

    timeline_items = [
        TimelineItem(
            id=item.id,
            key=item.key,
            title=item.title,
            type=item.type,
            status=item.status,
            status_category=await status_category_for(db, item.project_id, item.status),
            revision=item.revision,
            owner_id=item.owner_id,
            owner_name=(
                (item.owner.full_name or item.owner.username)
                if item.owner is not None
                else None
            ),
            parent_id=(item.parent_id if item.parent_id in item_by_id else None),
            parent_key=(
                item_by_id[item.parent_id].key
                if item.parent_id in item_by_id
                else None
            ),
            parent_title=(
                item_by_id[item.parent_id].title
                if item.parent_id in item_by_id
                else None
            ),
            start_date=item.start_date,
            due_date=item.due_date,
            milestone_id=item.milestone_id,
            milestone=(
                TimelineMilestoneBrief.model_validate(milestone_by_id[item.milestone_id])
                if item.milestone_id in milestone_by_id
                else None
            ),
        )
        for item in items
    ]

    dependencies: list[TimelineDependency] = []
    if item_by_id:
        links = (
            await db.scalars(
                select(WorkItemLink)
                .where(
                    WorkItemLink.link_type.in_(("blocks", "blocked_by")),
                    WorkItemLink.source_id.in_(item_by_id),
                    WorkItemLink.target_id.in_(item_by_id),
                )
                .order_by(WorkItemLink.created_at)
            )
        ).all()
        for link in links:
            source_id, target_id = (
                (link.source_id, link.target_id)
                if link.link_type == "blocks"
                else (link.target_id, link.source_id)
            )
            source = item_by_id.get(source_id)
            target = item_by_id.get(target_id)
            if source is None or target is None:
                continue
            dependencies.append(
                TimelineDependency(
                    id=link.id,
                    source_id=source_id,
                    target_id=target_id,
                    source_key=source.key,
                    target_key=target.key,
                    source_title=source.title,
                    target_title=target.title,
                )
            )

    return ProjectTimelineResponse(
        project_id=project_id,
        items=timeline_items,
        milestones=[TimelineMilestoneBrief.model_validate(item) for item in milestones],
        dependencies=dependencies,
        undated_item_count=sum(
            item.start_date is None or item.due_date is None for item in timeline_items
        ),
    )
