"""Sprint lifecycle services (JR-U04): start and complete.

Start enforces one active sprint per project; complete settles unfinished
items (move their memberships to the backlog or the next sprint) and writes
a final SprintSnapshot so reports stay stable after the sprint closes.
"""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.sprint_snapshot import SprintSnapshot
from app.scheduler.snapshot import _build_snapshot
from app.workflows.statuses import done_status_keys, status_category_for


class SprintLifecycleError(Exception):
    """Domain error carrying an HTTP status and a user-facing detail."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def start_sprint(db: AsyncSession, sprint: Sprint) -> Sprint:
    """Activate a planning sprint; only one active sprint per project."""
    if sprint.status != SprintStatus.planning:
        raise SprintLifecycleError(
            409, "只有规划中的迭代可以开始"
        )
    active = await db.scalar(
        select(Sprint.id).where(
            Sprint.project_id == sprint.project_id,
            Sprint.status == SprintStatus.active,
            Sprint.id != sprint.id,
        )
    )
    if active is not None:
        raise SprintLifecycleError(409, "该项目已有进行中的迭代")
    sprint.status = SprintStatus.active
    await db.flush()
    await db.refresh(sprint)
    return sprint


async def complete_sprint(
    db: AsyncSession,
    sprint: Sprint,
    *,
    move_unfinished: str,
    next_sprint_id: uuid.UUID | None,
) -> dict:
    """Complete an active sprint.

    Unfinished items (linked work item not in a done/closed status) are moved
    to the backlog (membership deleted) or into the next sprint of the same
    project (membership re-pointed). A final snapshot is written for today.
    """
    if sprint.status != SprintStatus.active:
        raise SprintLifecycleError(409, "只有进行中的迭代可以完成")

    next_sprint = await _resolve_next_sprint(
        db, sprint, move_unfinished, next_sprint_id
    )

    result = await db.execute(
        select(SprintItem).where(SprintItem.sprint_id == sprint.id)
    )
    items = list(result.scalars().all())
    done_statuses = await done_status_keys(db, sprint.project_id)
    done_items = [i for i in items if i.work_item.status in done_statuses]
    unfinished = [i for i in items if i.work_item.status not in done_statuses]

    moved = await _move_unfinished_items(db, unfinished, next_sprint)

    snapshot_date = datetime.now(UTC).date()
    snapshot = await _upsert_snapshot(
        db, sprint, items, snapshot_date, done_statuses=done_statuses
    )

    sprint.status = SprintStatus.completed
    await db.flush()
    await db.refresh(sprint)

    return {
        "completed_items": len(done_items),
        "unfinished_items": len(unfinished),
        "moved_items": moved,
        "snapshot_date": snapshot.snapshot_date,
        "snapshot": snapshot,
    }


async def _resolve_next_sprint(
    db: AsyncSession,
    sprint: Sprint,
    move_unfinished: str,
    next_sprint_id: uuid.UUID | None,
) -> Sprint | None:
    """Validate the unfinished-item destination; return the next sprint if any."""
    if move_unfinished == "next_sprint":
        if not next_sprint_id:
            raise SprintLifecycleError(422, "请选择承接未完成事项的下一个迭代")
        next_sprint = await db.get(Sprint, next_sprint_id)
        if next_sprint is None or next_sprint.project_id != sprint.project_id:
            raise SprintLifecycleError(422, "下一个迭代必须属于同一项目")
        if next_sprint.status not in (SprintStatus.planning, SprintStatus.active):
            raise SprintLifecycleError(422, "下一个迭代必须是规划中或进行中的迭代")
        return next_sprint
    if move_unfinished != "backlog":
        raise SprintLifecycleError(422, "未完成事项只能移到 backlog 或下一个迭代")
    return None


async def _move_unfinished_items(
    db: AsyncSession, unfinished: list[SprintItem], next_sprint: Sprint | None
) -> int:
    """Settle unfinished memberships; return how many moved to the next sprint."""
    if next_sprint is None:
        if unfinished:
            await db.execute(
                delete(SprintItem).where(
                    SprintItem.id.in_([i.id for i in unfinished])
                )
            )
        return 0
    existing = set(
        await db.scalars(
            select(SprintItem.work_item_id).where(
                SprintItem.sprint_id == next_sprint.id
            )
        )
    )
    moved = 0
    for item in unfinished:
        if item.work_item_id in existing:
            # Already a member of the target sprint: drop the stale row.
            await db.delete(item)
        else:
            item.sprint_id = next_sprint.id
            existing.add(item.work_item_id)
            moved += 1
    return moved


async def _upsert_snapshot(
    db: AsyncSession,
    sprint: Sprint,
    items: list[SprintItem],
    snapshot_date: date,
    *,
    done_statuses: set[str] | None = None,
) -> SprintSnapshot:
    """Write today's final snapshot, replacing any same-day row (idempotent)."""
    existing = await db.scalar(
        select(SprintSnapshot).where(
            SprintSnapshot.sprint_id == sprint.id,
            SprintSnapshot.snapshot_date == snapshot_date,
        )
    )
    if existing is not None:
        await db.delete(existing)
        await db.flush()
    if done_statuses is None:
        done_statuses = await done_status_keys(db, sprint.project_id)
    status_categories: dict[str, str] = {}
    for item in items:
        status = item.work_item.status
        if status not in status_categories:
            status_categories[status] = await status_category_for(
                db, sprint.project_id, status
            )
    snapshot = _build_snapshot(
        sprint, items, snapshot_date, done_statuses, status_categories
    )
    db.add(snapshot)
    await db.flush()
    return snapshot
