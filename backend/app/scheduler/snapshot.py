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

        for sprint in sprints:
            # Check if today's snapshot already exists
            existing = await db.execute(
                select(SprintSnapshot).where(
                    SprintSnapshot.sprint_id == sprint.id,
                    SprintSnapshot.snapshot_date == date.today(),
                )
            )
            if existing.scalar_one_or_none():
                continue

            # Count items and points
            items_result = await db.execute(
                select(SprintItem).where(SprintItem.sprint_id == sprint.id)
            )
            items = items_result.scalars().all()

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
