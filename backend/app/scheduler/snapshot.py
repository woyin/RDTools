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
        # Find all active sprints
        result = await db.execute(
            select(Sprint).where(Sprint.status == "active")
        )
        sprints = result.scalars().all()

        if not sprints:
            logger.info("No active sprints; nothing to snapshot")
            return 0

        sprint_ids = [s.id for s in sprints]
        # Batch-load today's snapshots so we can skip already-snapshotted sprints
        # without one SELECT per sprint (avoids an N+1 in the loop below).
        already_done_result = await db.execute(
            select(SprintSnapshot.sprint_id).where(
                SprintSnapshot.sprint_id.in_(sprint_ids),
                SprintSnapshot.snapshot_date == date.today(),
            )
        )
        already_done = {row[0] for row in already_done_result.all()}

        # Batch-load all sprint items for active sprints, grouped by sprint.
        all_items_result = await db.execute(
            select(SprintItem).where(SprintItem.sprint_id.in_(sprint_ids))
        )
        items_by_sprint: dict = {}
        for item in all_items_result.scalars().all():
            items_by_sprint.setdefault(item.sprint_id, []).append(item)

        for sprint in sprints:
            if sprint.id in already_done:
                continue

            items = items_by_sprint.get(sprint.id, [])

            total_items = len(items)
            completed_items = sum(
                1 for i in items if i.status == SprintItemStatus.done.value
            )
            total_points = sum(i.story_points or 0 for i in items)
            completed_points = sum(
                i.story_points or 0
                for i in items
                if i.status == SprintItemStatus.done.value
            )
            remaining_hours = sum(
                i.story_points or 0
                for i in items
                if i.status != SprintItemStatus.done.value
            )

            snapshot = SprintSnapshot(
                sprint_id=sprint.id,
                snapshot_date=date.today(),
                total_items=total_items,
                completed_items=completed_items,
                total_points=total_points,
                completed_points=completed_points,
                remaining_hours=remaining_hours,
            )
            db.add(snapshot)
            created += 1

        await db.commit()

    logger.info("Daily sprint snapshots completed: %d created", created)
    return created
