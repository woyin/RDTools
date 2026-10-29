"""Work item type hierarchy rules (JR-M02).

Rules enforced on every write that sets a type or a parent:

- ``epic`` may not have a parent.
- ``subtask`` must have a parent, and that parent may not be a
  ``subtask`` or an ``epic``.
- every other type may have no parent, or a parent of type ``epic``.
- parent and child must belong to the same project (existing
  ``ensure_work_item_associations`` rule, kept in one place).
- no cycles: the proposed parent chain must not lead back to the item.

Existence / self-parent / same-project checks stay in
``app.work_items.access.ensure_work_item_associations``; this module adds
the type-shaped rules and cycle detection on top.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem, WorkItemType

EPIC = "epic"
SUBTASK = "subtask"


def allowed_direct_child_types(parent_type: str) -> frozenset[str]:
    """The same type rule serves writes and new AI candidate construction."""
    if parent_type == SUBTASK:
        return frozenset()
    if parent_type == EPIC:
        return frozenset(t.value for t in WorkItemType if t.value not in {EPIC, SUBTASK})
    if parent_type not in {t.value for t in WorkItemType}:
        raise ValueError("unknown parent type")
    return frozenset({SUBTASK})


async def _resolve_parent_item(
    db: AsyncSession,
    *,
    parent_id: uuid.UUID | None,
    work_item_id: uuid.UUID | None,
) -> WorkItem | None:
    """Load the proposed parent, rejecting self-parenting and missing rows."""
    if parent_id is None:
        return None
    if work_item_id is not None and parent_id == work_item_id:
        raise HTTPException(status_code=422, detail="父事项不能是事项自身")
    parent = await db.get(WorkItem, parent_id)
    if parent is None:
        raise HTTPException(status_code=422, detail="父事项不存在")
    return parent


def _ensure_type_placement(item_type: str, parent: WorkItem | None) -> None:
    """Apply the type-shaped parent rules for the proposed type."""
    if item_type == EPIC:
        if parent is not None:
            raise HTTPException(status_code=422, detail="epic 不能有父事项")
        return

    if item_type == SUBTASK:
        if parent is None:
            raise HTTPException(status_code=422, detail="subtask 必须有父事项")
        if item_type not in allowed_direct_child_types(parent.type):
            raise HTTPException(
                status_code=422,
                detail="subtask 的父事项不能是 subtask 或 epic",
            )
    elif parent is not None and item_type not in allowed_direct_child_types(parent.type):
        raise HTTPException(status_code=422, detail="该类型的父事项只能是 epic")


async def _ensure_no_cycle(
    db: AsyncSession,
    *,
    parent_id: uuid.UUID | None,
    work_item_id: uuid.UUID | None,
) -> None:
    """Walk the ancestor chain from the proposed parent to reject cycles."""
    seen: set[uuid.UUID] = set()
    cursor_id = parent_id
    while cursor_id is not None:
        if work_item_id is not None and cursor_id == work_item_id:
            raise HTTPException(status_code=422, detail="父子层级不能成环")
        if cursor_id in seen:
            # A loop already present in legacy data; this write does not
            # make it worse, so report nothing and stop walking.
            break
        seen.add(cursor_id)
        cursor = await db.get(WorkItem, cursor_id)
        if cursor is None:
            break
        cursor_id = cursor.parent_id


async def validate_type_hierarchy(
    db: AsyncSession,
    *,
    item_type: str,
    parent_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
    work_item_id: uuid.UUID | None = None,
) -> None:
    """Raise 422 when ``(item_type, parent_id)`` violates the hierarchy."""

    parent = await _resolve_parent_item(
        db, parent_id=parent_id, work_item_id=work_item_id
    )
    _ensure_type_placement(item_type, parent)
    await _ensure_no_cycle(db, parent_id=parent_id, work_item_id=work_item_id)
