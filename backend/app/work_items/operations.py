"""Shared persistence helpers for Work Item bulk CRUD operations."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem


async def load_work_items_in_order(
    db: AsyncSession, work_item_ids: Sequence[uuid.UUID]
) -> list[WorkItem]:
    """Load rows once and restore the order requested by the caller."""

    if not work_item_ids:
        return []
    result = await db.execute(
        select(WorkItem).where(WorkItem.id.in_(list(dict.fromkeys(work_item_ids))))
    )
    by_id = {item.id: item for item in result.scalars().all()}
    return [by_id[item_id] for item_id in work_item_ids if item_id in by_id]


async def persist_bulk_work_items(
    db: AsyncSession, work_items: Sequence[WorkItem]
) -> list[WorkItem]:
    """Flush a group once and return rows in insertion order."""

    if not work_items:
        return []
    db.add_all(list(work_items))
    await db.flush()
    return await load_work_items_in_order(db, [item.id for item in work_items])


def build_bulk_work_items(
    item_data: Sequence[Mapping[str, Any]],
    *,
    portfolio_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
    reporter_id: uuid.UUID,
) -> list[WorkItem]:
    """Construct bulk-create entities without touching the session."""

    return [
        WorkItem(
            **dict(data),
            portfolio_id=portfolio_id,
            team_id=team_id,
            project_id=project_id,
            reporter_id=reporter_id,
        )
        for data in item_data
    ]
