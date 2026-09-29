"""Project-scoped work item keys (JR-M01).

A key is ``{project.key}-{number}`` where ``number`` is allocated
atomically from ``projects.next_work_item_number`` (``UPDATE ... RETURNING``
in the same transaction as the insert, so a rollback leaves no gap).
Items that move between projects keep their old keys resolvable through
``work_item_key_aliases``.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.work_item import WorkItem, WorkItemKeyAlias


async def allocate_work_item_number(db: AsyncSession, project_id: uuid.UUID) -> int:
    """Atomically hand out the next project-scoped number.

    Increments the project counter and returns the number the caller should
    use (counter starts at 1, so the first allocation returns 1). Runs as a
    single ``UPDATE ... RETURNING`` — concurrent creators serialize on the
    row lock and get distinct numbers.
    """

    result = await db.execute(
        update(Project)
        .where(Project.id == project_id)
        .values(next_work_item_number=Project.next_work_item_number + 1)
        .returning(Project.next_work_item_number)
    )
    return int(result.scalar_one()) - 1


def parse_work_item_key(key: str) -> tuple[str, int] | None:
    """Split ``PROJ-12`` into ``("PROJ", 12)``; None when not key-shaped."""

    head, _, tail = key.rpartition("-")
    if not head or not tail.isdigit():
        return None
    number = int(tail)
    if number < 1:
        return None
    return head, number


async def record_key_alias(db: AsyncSession, work_item_id: uuid.UUID, key: str) -> None:
    """Keep an old key resolvable; idempotent per (key, work item)."""

    existing = await db.scalar(
        select(WorkItemKeyAlias).where(WorkItemKeyAlias.key == key)
    )
    if existing is not None:
        return
    db.add(WorkItemKeyAlias(key=key, work_item_id=work_item_id))


async def resolve_work_item_key(db: AsyncSession, key: str) -> WorkItem | None:
    """Resolve a canonical key or a moved-item alias to its work item."""

    parsed = parse_work_item_key(key)
    if parsed is not None:
        project_key, number = parsed
        project_id = await db.scalar(select(Project.id).where(Project.key == project_key))
        if project_id is not None:
            item = await db.scalar(
                select(WorkItem).where(
                    WorkItem.project_id == project_id,
                    WorkItem.number == number,
                )
            )
            if item is not None:
                return item
    alias_work_item_id = await db.scalar(
        select(WorkItemKeyAlias.work_item_id).where(WorkItemKeyAlias.key == key)
    )
    if alias_work_item_id is not None:
        return await db.get(WorkItem, alias_work_item_id)
    return None
