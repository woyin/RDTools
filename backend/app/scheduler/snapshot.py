"""Sprint snapshot scheduler: daily snapshot creation for active sprints."""

from datetime import date

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.core.observability.logging import get_logger

logger = get_logger("app.scheduler.snapshot")
from app.models.sprint import Sprint, SprintItem, SprintItemStatus
from app.models.sprint_snapshot import SprintSnapshot


async def take_daily_snapshots() -> int:
    """Create a SprintSnapshot for every active sprint.

    Returns the number of snapshots created.
    """
    created = 0
    logger.info("Starting daily sprint snapshot job")
    async with async_session() as db:
        sprints = list(
            (await db.execute(select(Sprint).where(Sprint.status == "active")))
            .scalars()
            .all()
        )
        if not sprints:
            logger.info("No active sprints; nothing to snapshot")
            return 0

        sprint_ids = [s.id for s in sprints]
        already_done = await _already_snapshotted(db, sprint_ids)
        items_by_sprint = await _items_grouped_by_sprint(db, sprint_ids)

        for sprint in sprints:
            if sprint.id in already_done:
                continue
            db.add(_build_snapshot(sprint, items_by_sprint.get(sprint.id, [])))
            created += 1

        await db.commit()

    logger.info("Daily sprint snapshots completed: %d created", created)
    return created


async def _already_snapshotted(
    db: AsyncSession, sprint_ids: list
) -> set:
    """Sprint ids already snapshotted today (single query, no N+1)."""
    result = await db.execute(
        select(SprintSnapshot.sprint_id).where(
            SprintSnapshot.sprint_id.in_(sprint_ids),
            SprintSnapshot.snapshot_date == date.today(),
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


def _build_snapshot(sprint: Sprint, items: list[SprintItem]) -> SprintSnapshot:
    """Aggregate a sprint's items into a snapshot row."""
    done_items = [i for i in items if i.status == SprintItemStatus.done.value]
    return SprintSnapshot(
        sprint_id=sprint.id,
        snapshot_date=date.today(),
        total_items=len(items),
        completed_items=len(done_items),
        total_points=sum(i.story_points or 0 for i in items),
        completed_points=sum(i.story_points or 0 for i in done_items),
        remaining_hours=sum(
            i.story_points or 0
            for i in items
            if i.status != SprintItemStatus.done.value
        ),
    )
