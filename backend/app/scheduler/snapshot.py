"""Sprint snapshot scheduler: daily snapshot creation for active sprints."""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.core.observability.logging import get_logger

logger = get_logger("app.scheduler.snapshot")
from app.models.sprint import Sprint, SprintItem

# JR-M09: "done" reads from the linked work item (done/closed).
_DONE_STATUSES = ("done", "closed")
from app.models.sprint_snapshot import SprintSnapshot
from app.workflows.statuses import done_status_keys, status_category_for
from app.work_items.categories import STATUS_CATEGORIES


async def take_daily_snapshots(
    *,
    db: AsyncSession | None = None,
    project_id: uuid.UUID | None = None,
    snapshot_date: date | None = None,
) -> int:
    """Create a SprintSnapshot for active sprints in one project or all projects.

    When called by a durable worker, the caller's transaction also commits the
    job result. The optional standalone form preserves the existing service API.
    """
    snapshot_date = snapshot_date or datetime.now(UTC).date()
    if db is not None:
        return await _take_daily_snapshots(db, project_id, snapshot_date)
    async with async_session() as session:
        created = await _take_daily_snapshots(session, project_id, snapshot_date)
        await session.commit()
    return created


async def _take_daily_snapshots(
    db: AsyncSession,
    project_id: uuid.UUID | None,
    snapshot_date: date,
) -> int:
    created = 0
    logger.info("Starting daily sprint snapshot job")
    conditions = [Sprint.status == "active"]
    if project_id is not None:
        conditions.append(Sprint.project_id == project_id)
    sprints = list(
        (await db.execute(select(Sprint).where(*conditions))).scalars().all()
    )
    if not sprints:
        logger.info("No active sprints; nothing to snapshot")
        return 0

    sprint_ids = [s.id for s in sprints]
    already_done = await _already_snapshotted(db, sprint_ids, snapshot_date)
    items_by_sprint = await _items_grouped_by_sprint(db, sprint_ids)

    for sprint in sprints:
        if sprint.id in already_done:
            continue
        sprint_items = items_by_sprint.get(sprint.id, [])
        done_statuses = await done_status_keys(db, sprint.project_id)
        status_categories: dict[str, str] = {}
        for item in sprint_items:
            status = item.work_item.status
            if status not in status_categories:
                status_categories[status] = await status_category_for(
                    db, sprint.project_id, status
                )
        db.add(_build_snapshot(
            sprint, sprint_items, snapshot_date, done_statuses, status_categories
        ))
        created += 1

    logger.info("Daily sprint snapshots completed: %d created", created)
    return created


async def _already_snapshotted(
    db: AsyncSession, sprint_ids: list, snapshot_date: date
) -> set:
    """Sprint ids already snapshotted today (single query, no N+1)."""
    result = await db.execute(
        select(SprintSnapshot.sprint_id).where(
            SprintSnapshot.sprint_id.in_(sprint_ids),
            SprintSnapshot.snapshot_date == snapshot_date,
        )
    )
    return {row[0] for row in result.all()}


async def _items_grouped_by_sprint(db: AsyncSession, sprint_ids: list) -> dict:
    """All sprint items for active sprints, grouped by sprint id."""
    result = await db.execute(
        select(SprintItem).where(SprintItem.sprint_id.in_(sprint_ids))
    )
    grouped: dict = {}
    for item in result.scalars().all():
        grouped.setdefault(item.sprint_id, []).append(item)
    return grouped


def _build_snapshot(
    sprint: Sprint,
    items: list[SprintItem],
    snapshot_date: date,
    done_statuses: set[str] | None = None,
    status_categories: dict[str, str] | None = None,
) -> SprintSnapshot:
    """Aggregate a sprint's items into a snapshot row.

    JR-M09: state and story points live on the linked work item.
    """
    statuses = set(_DONE_STATUSES) if done_statuses is None else done_statuses
    categories = status_categories or {}
    def category_for(item: SprintItem) -> str:
        status = item.work_item.status
        return categories.get(status) or (
            "done" if status in statuses else STATUS_CATEGORIES.get(status, "todo")
        )

    snapshot_items = [
        {
            "work_item_id": str(item.work_item_id),
            "story_points": (
                float(item.work_item.story_points)
                if item.work_item.story_points is not None else None
            ),
            "category": category_for(item),
        }
        for item in items
    ]
    done_items = [item for item in items if category_for(item) == "done"]
    total_points = sum(
        float(item.work_item.story_points)
        for item in items if item.work_item.story_points is not None
    )
    completed_points = sum(
        float(item.work_item.story_points)
        for item in done_items if item.work_item.story_points is not None
    )
    return SprintSnapshot(
        sprint_id=sprint.id,
        snapshot_date=snapshot_date,
        total_items=len(items),
        completed_items=len(done_items),
        total_points=total_points,
        completed_points=completed_points,
        remaining_hours=sum(
            float(i.work_item.remaining_estimate or 0)
            for i in items
            if category_for(i) != "done"
        ),
        snapshot_items=snapshot_items,
    )
