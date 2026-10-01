"""Shared persistence helpers for Work Item bulk CRUD operations."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit_logs.service import AuditService
from app.core.permissions import PermissionAction
from app.models.component import Component, WorkItemComponent
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal, ensure_work_item_access
from app.work_items.labels import apply_labels
from app.work_items.schemas import BulkEditRequest
from app.work_items.status import (
    BatchStatusTransitionRejected,
    StatusTransitionFailure,
    change_work_items_status,
)

_BULK_EDIT_MAX = 500
_ACTIVE_SPRINT_STATUSES = (SprintStatus.planning, SprintStatus.active)


class BulkEditRejected(ValueError):
    """JR-U07: raised after the atomic preflight found item-scoped failures.

    Nothing has been written when this is raised — callers get a full
    explanation per item instead of a partial success.
    """

    def __init__(self, failures: list[StatusTransitionFailure]):
        self.failures = tuple(failures)
        super().__init__("批量编辑未通过全部校验，未做任何修改")

    @property
    def has_revision_conflict(self) -> bool:
        return any(failure.code == "revision_conflict" for failure in self.failures)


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


async def _existing_sprint_memberships(
    db: AsyncSession, work_item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[uuid.UUID, SprintStatus]]]:
    """Map work_item_id -> [(sprint_id, sprint_status), ...] for memberships."""

    if not work_item_ids:
        return {}
    rows = (
        await db.execute(
            select(SprintItem.work_item_id, Sprint.id, Sprint.status).join(
                Sprint, Sprint.id == SprintItem.sprint_id
            )
        )
    ).all()
    result: dict[uuid.UUID, list[tuple[uuid.UUID, SprintStatus]]] = {}
    for work_item_id, sprint_id, sprint_status in rows:
        result.setdefault(work_item_id, []).append((sprint_id, sprint_status))
    return result


async def bulk_edit_work_items(
    db: AsyncSession,
    user: User,
    data: BulkEditRequest,
) -> list[WorkItem]:
    """JR-U07: atomic bulk edit — everything succeeds or nothing changes.

    A full per-item preflight (existence, permission, expected revision,
    referential integrity) runs before any write. ``status`` reuses the
    governed batch transition path (JR-W02); the remaining fields are plain
    attribute edits with a single revision bump per changed item. Failures
    are returned per item as :class:`StatusTransitionFailure` rows.
    """

    operations: list[str] = []
    if data.status is not None:
        operations.append("status")
    if data.owner_id is not None:
        operations.append("owner_id")
    if data.priority is not None:
        operations.append("priority")
    if data.labels_add:
        operations.append("labels_add")
    if data.labels_remove:
        operations.append("labels_remove")
    if data.sprint_id is not None:
        operations.append("sprint_id")
    if data.component_id is not None:
        operations.append("component_id")
    if not operations:
        raise BulkEditRejected(
            [
                StatusTransitionFailure(
                    work_item_id=data.ids[0],
                    code="invalid_transition",
                    reason="批量编辑至少需要一个编辑操作",
                )
            ]
        )

    ids = list(dict.fromkeys(data.ids))
    principal = WorkItemPrincipal.from_request(user)

    # ---- referential preflight (global targets) --------------------------
    failures: list[StatusTransitionFailure] = []
    new_owner: User | None = None
    if data.owner_id is not None:
        new_owner = await db.get(User, data.owner_id)
        if new_owner is None:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=ids[0], code="not_found", reason="目标负责人不存在"
                )
            )
    new_component: Component | None = None
    if data.component_id is not None:
        new_component = await db.get(Component, data.component_id)
        if new_component is None:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=ids[0], code="not_found", reason="目标组件不存在"
                )
            )
    new_sprint: Sprint | None = None
    if data.sprint_id is not None:
        new_sprint = await db.get(Sprint, data.sprint_id)
        if new_sprint is None:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=ids[0], code="not_found", reason="目标迭代不存在"
                )
            )

    # ---- load items (labels eagerly: async lazy-load is unavailable) -----
    result = await db.execute(
        select(WorkItem)
        .where(WorkItem.id.in_(ids))
        .options(selectinload(WorkItem.labels))
    )
    by_id = {item.id: item for item in result.scalars().all()}
    ordered = [by_id[item_id] for item_id in ids if item_id in by_id]

    memberships = await _existing_sprint_memberships(db, ids) if new_sprint else {}
    component_links: set[tuple[uuid.UUID, uuid.UUID]] = set()
    if new_component:
        rows = await db.execute(
            select(WorkItemComponent.work_item_id, WorkItemComponent.component_id).where(
                WorkItemComponent.work_item_id.in_(ids),
                WorkItemComponent.component_id == new_component.id,
            )
        )
        component_links = {(row[0], row[1]) for row in rows.all()}

    # ---- per-item preflight ----------------------------------------------
    for item_id in ids:
        item = by_id.get(item_id)
        if item is None:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=item_id, code="not_found", reason="事项不存在"
                )
            )
            continue
        try:
            await ensure_work_item_access(db, principal, item, PermissionAction.edit)
        except HTTPException as exc:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=item_id,
                    code="invalid_transition",
                    reason=exc.detail if isinstance(exc.detail, str) else "无权编辑该事项",
                )
            )
            continue
        expected = (data.expected_revisions or {}).get(item_id)
        if expected is not None and item.revision != expected:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=item_id,
                    code="revision_conflict",
                    reason="事项已被其他人更新，请刷新后重试",
                )
            )
            continue
        if new_sprint is not None:
            if item.project_id != new_sprint.project_id:
                failures.append(
                    StatusTransitionFailure(
                        work_item_id=item_id,
                        code="invalid_transition",
                        reason="工作事项不属于该迭代所在项目",
                    )
                )
                continue
            for sprint_id, sprint_status in memberships.get(item_id, []):
                if sprint_id != new_sprint.id and sprint_status in _ACTIVE_SPRINT_STATUSES:
                    failures.append(
                        StatusTransitionFailure(
                            work_item_id=item_id,
                            code="invalid_transition",
                            reason="该事项已在进行中的迭代中",
                        )
                    )
                    break

    if failures:
        raise BulkEditRejected(failures)

    # ---- writes: governed status path first, then plain field edits ------
    if data.status is not None:
        try:
            await change_work_items_status(
                db,
                user,
                ids,
                getattr(data.status, "value", data.status),
                expected_revisions=data.expected_revisions,
            )
        except BatchStatusTransitionRejected as exc:
            raise BulkEditRejected(list(exc.failures)) from exc

    changed_fields_per_item: dict[uuid.UUID, list[str]] = {}
    remove_keys = {name.lower() for name in (data.labels_remove or [])}
    for item in ordered:
        item_fields: list[str] = []
        if new_owner is not None and item.owner_id != new_owner.id:
            item.owner_id = new_owner.id
            item_fields.append("owner_id")
        if data.priority is not None and item.priority != data.priority.value:
            item.priority = data.priority
            item_fields.append("priority")
        if (data.labels_add or remove_keys) and item.project_id is not None:
            current = {label.name_lower: label.name for label in item.labels}
            merged = [name for key, name in current.items() if key not in remove_keys]
            existing_keys = set(current)
            for name in data.labels_add or []:
                key = name.lower()
                if key not in existing_keys:
                    merged.append(name)
                    existing_keys.add(key)
            wanted = sorted(merged)
            current_sorted = sorted(current.values())
            if wanted != current_sorted:
                await apply_labels(db, item, merged, project_id=item.project_id)
                item_fields.append("labels")
        if new_sprint is not None and not any(
            sprint_id == new_sprint.id for sprint_id, _ in memberships.get(item.id, [])
        ):
            db.add(SprintItem(sprint_id=new_sprint.id, work_item_id=item.id))
            item_fields.append("sprint_id")
        if (
            new_component is not None
            and (item.id, new_component.id) not in component_links
        ):
            db.add(WorkItemComponent(work_item_id=item.id, component_id=new_component.id))
            item_fields.append("component_id")
        if item_fields:
            item.revision = item.revision + 1
            changed_fields_per_item[item.id] = item_fields

    await db.flush()
    # updated_at carries a server-side onupdate: reload it now so later
    # serialization (pydantic) never triggers a lazy refresh (MissingGreenlet).
    for item in ordered:
        if item.id in changed_fields_per_item:
            await db.refresh(item)
    if changed_fields_per_item:
        await AuditService.log_work_item_mutation(
            db,
            user_id=user.id,
            action="work_item.bulk_edit",
            entity_id="bulk",
            entrypoint="http",
            changed_fields=sorted({f for fs in changed_fields_per_item.values() for f in fs}),
            extra={
                "item_count": len(changed_fields_per_item),
                "item_ids": [str(i) for i in changed_fields_per_item],
                "operations": operations,
            },
        )
    return ordered
