"""Work Item status catalog operations and category resolution."""

from __future__ import annotations

import re
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow_status import WorkflowStatus
from app.work_items.categories import STATUS_CATEGORIES, StatusCategory
from app.models.work_item import WorkItem

SYSTEM_STATUS_DEFINITIONS: tuple[dict[str, str | int], ...] = (
    {"key": "needs_triage", "name": "待整理", "category": "todo", "position": 10},
    {"key": "needs_review", "name": "待评审", "category": "todo", "position": 20},
    {"key": "ready_for_planning", "name": "待排期", "category": "todo", "position": 30},
    {"key": "in_progress", "name": "进行中", "category": "in_progress", "position": 40},
    {"key": "needs_validation", "name": "待验证", "category": "in_progress", "position": 50},
    {"key": "done", "name": "已完成", "category": "done", "position": 60},
    {"key": "closed", "name": "已关闭", "category": "done", "position": 70},
)
_SYSTEM_BY_KEY = {str(row["key"]): row for row in SYSTEM_STATUS_DEFINITIONS}
_STATUS_CACHE_KEY = "rdtools_workflow_status_cache"
_STATUS_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,49}$")
STATUS_CATEGORY_NAMES = frozenset({"todo", "in_progress", "done"})


def is_system_status(key: str) -> bool:
    return key in _SYSTEM_BY_KEY


def validate_status_key(key: str) -> str:
    if not _STATUS_KEY_RE.fullmatch(key):
        raise HTTPException(
            status_code=422,
            detail="状态 key 必须是以小写字母开头的 slug（仅含小写字母、数字和下划线）",
        )
    return key


async def ensure_project_statuses(db: AsyncSession, project_id: uuid.UUID) -> None:
    """Create any missing protected system statuses for one project."""
    existing = set(
        (
            await db.scalars(
                select(WorkflowStatus.key).where(
                    WorkflowStatus.project_id == project_id,
                    WorkflowStatus.is_system.is_(True),
                )
            )
        ).all()
    )
    for definition in SYSTEM_STATUS_DEFINITIONS:
        key = str(definition["key"])
        if key in existing:
            continue
        db.add(
            WorkflowStatus(
                project_id=project_id,
                key=key,
                name=str(definition["name"]),
                category=str(definition["category"]),
                position=int(definition["position"]),
                is_system=True,
                is_active=True,
            )
        )
    await db.flush()
    db.info.pop(_STATUS_CACHE_KEY, None)


async def list_project_statuses(
    db: AsyncSession, project_id: uuid.UUID
) -> list[WorkflowStatus]:
    """Return the project's statuses in display order.

    Migration-created projects have persisted system rows. The fallback
    keeps test-created and pre-migration in-memory projects compatible.
    """
    rows = list(
        (
            await db.scalars(
                select(WorkflowStatus)
                .where(WorkflowStatus.project_id == project_id)
                .order_by(WorkflowStatus.position, WorkflowStatus.key)
            )
        ).all()
    )
    present = {row.key for row in rows}
    for definition in SYSTEM_STATUS_DEFINITIONS:
        key = str(definition["key"])
        if key in present:
            continue
        rows.append(
            WorkflowStatus(
                project_id=project_id,
                key=key,
                name=str(definition["name"]),
                category=str(definition["category"]),
                position=int(definition["position"]),
                is_system=True,
                is_active=True,
            )
        )
    return sorted(rows, key=lambda row: (row.position, row.key))


async def status_category_for(
    db: AsyncSession, project_id: uuid.UUID | None, key: str
) -> StatusCategory:
    """Resolve a key's lifecycle category in its project scope."""
    if project_id is not None:
        cache = db.info.setdefault(_STATUS_CACHE_KEY, {})
        cache_key = (project_id, key)
        if cache_key not in cache:
            cache[cache_key] = await db.scalar(
                select(WorkflowStatus.category).where(
                    WorkflowStatus.project_id == project_id,
                    WorkflowStatus.key == key,
                )
            )
        category = cache[cache_key]
        if category is not None:
            return category  # type: ignore[return-value]
    if key in STATUS_CATEGORIES:
        return STATUS_CATEGORIES[key]
    # Historical imports and older records can contain statuses that no
    # longer have a catalog entry. Keep them in the open-work bucket for
    # reporting; every status write is still rejected by ensure_status_is_active.
    return "todo"


async def ensure_status_is_active(
    db: AsyncSession, project_id: uuid.UUID | None, key: str
) -> None:
    """Reject unknown or inactive status keys before a work-item write."""
    if project_id is None:
        if key not in STATUS_CATEGORIES:
            raise HTTPException(status_code=422, detail=f"无项目事项不支持状态 {key}")
        return
    status_row = await db.scalar(
        select(WorkflowStatus).where(
            WorkflowStatus.project_id == project_id,
            WorkflowStatus.key == key,
        )
    )
    if status_row is not None:
        if not status_row.is_active:
            raise HTTPException(status_code=422, detail=f"状态 {key} 已停用")
        return
    # In-memory fixtures and migrated projects always contain built-ins in
    # production; retain built-in write compatibility when no row is present.
    if key not in STATUS_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"项目中不存在有效状态 {key}")


async def done_status_keys(db: AsyncSession, project_id: uuid.UUID) -> set[str]:
    keys = set(
        (
            await db.scalars(
                select(WorkflowStatus.key).where(
                    WorkflowStatus.project_id == project_id,
                    WorkflowStatus.category == "done",
                    WorkflowStatus.is_active.is_(True),
                )
            )
        ).all()
    )
    keys.update(key for key, category in STATUS_CATEGORIES.items() if category == "done")
    return keys


async def disable_status(
    db: AsyncSession, status: WorkflowStatus
) -> WorkflowStatus:
    """Disable an unused custom status; statuses are never physically deleted."""
    if status.is_system:
        raise HTTPException(status_code=409, detail="系统状态不能停用")
    count = int(
        await db.scalar(
            select(func.count(WorkItem.id)).where(
                WorkItem.project_id == status.project_id,
                WorkItem.status == status.key,
            )
        )
        or 0
    )
    if count:
        raise HTTPException(
            status_code=409,
            detail={"message": "状态仍被事项使用，请先批量流转", "work_item_count": count},
        )
    status.is_active = False
    db.info.pop(_STATUS_CACHE_KEY, None)
    await db.flush()
    return status
