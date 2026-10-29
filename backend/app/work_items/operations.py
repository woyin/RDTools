"""Shared persistence helpers for Work Item bulk CRUD operations."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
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
    StatusFailureCode,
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
            select(SprintItem.work_item_id, Sprint.id, Sprint.status)
            .join(Sprint, Sprint.id == SprintItem.sprint_id)
            .where(SprintItem.work_item_id.in_(list(dict.fromkeys(work_item_ids))))
        )
    ).all()
    result: dict[uuid.UUID, list[tuple[uuid.UUID, SprintStatus]]] = {}
    for work_item_id, sprint_id, sprint_status in rows:
        result.setdefault(work_item_id, []).append((sprint_id, sprint_status))
    return result


_EDIT_OPERATION_ATTRIBUTES = (
    "status",
    "owner_id",
    "priority",
    "labels_add",
    "labels_remove",
    "sprint_id",
    "component_id",
)


def _requested_operations(data: BulkEditRequest) -> list[str]:
    """Names of the edit operations present in the batch payload."""

    return [name for name in _EDIT_OPERATION_ATTRIBUTES if getattr(data, name)]


def _failure(
    work_item_id: uuid.UUID, code: StatusFailureCode, reason: str
) -> StatusTransitionFailure:
    return StatusTransitionFailure(work_item_id=work_item_id, code=code, reason=reason)


async def _batch_edit_access_failures(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    items: Sequence[WorkItem],
) -> dict[uuid.UUID, StatusTransitionFailure]:
    """Per-item permission failures using one access check per project.

    Every item of one project shares the same project-level verdict, so a
    batch of 500 items costs one check per distinct project instead of one
    check per item. Items without a project keep their reporter rule and stay
    item-scoped.
    """

    failures: dict[uuid.UUID, StatusTransitionFailure] = {}
    checked_projects: set[uuid.UUID] = set()
    for item in items:
        project_id = item.project_id
        if project_id is not None and project_id in checked_projects:
            continue
        try:
            await ensure_work_item_access(db, principal, item, PermissionAction.edit)
        except HTTPException as exc:
            failures[item.id] = _failure(
                item.id,
                "invalid_transition",
                exc.detail if isinstance(exc.detail, str) else "无权编辑该事项",
            )
        finally:
            if project_id is not None:
                checked_projects.add(project_id)
    return failures


def _item_preflight_failure(
    item: WorkItem | None,
    item_id: uuid.UUID,
    expected_revision: int | None,
    new_sprint: Sprint | None,
    memberships: dict[uuid.UUID, list[tuple[uuid.UUID, SprintStatus]]],
) -> StatusTransitionFailure | None:
    """First item-scoped preflight failure, or None when the item passes."""

    if item is None:
        return _failure(item_id, "not_found", "事项不存在")
    if expected_revision is not None and item.revision != expected_revision:
        return _failure(item_id, "revision_conflict", "事项已被其他人更新，请刷新后重试")
    if new_sprint is None:
        return None
    if item.project_id != new_sprint.project_id:
        return _failure(item_id, "invalid_transition", "工作事项不属于该迭代所在项目")
    if any(
        sprint_id != new_sprint.id and sprint_status in _ACTIVE_SPRINT_STATUSES
        for sprint_id, sprint_status in memberships.get(item_id, [])
    ):
        return _failure(item_id, "invalid_transition", "该事项已在进行中的迭代中")
    return None


def _batch_label_plan(
    items: Sequence[WorkItem],
    labels_add: list[str] | None,
    labels_remove: list[str] | None,
) -> dict[uuid.UUID, list[str]]:
    """Plan the resulting label list per item without touching the session.

    Only items whose label set actually changes appear in the result, so the
    write phase keeps replace-all semantics without redundant flushes.
    """

    remove_keys = {name.lower() for name in (labels_remove or [])}
    add_names = list(dict.fromkeys(labels_add or []))
    if not add_names and not remove_keys:
        return {}
    plan: dict[uuid.UUID, list[str]] = {}
    for item in items:
        if item.project_id is None:
            continue
        current = {label.name_lower: label.name for label in item.labels}
        merged = [name for key, name in current.items() if key not in remove_keys]
        existing_keys = set(current)
        for name in add_names:
            key = name.lower()
            if key not in existing_keys:
                merged.append(name)
                existing_keys.add(key)
        if sorted(merged) != sorted(current.values()):
            plan[item.id] = merged
    return plan


@dataclass(slots=True)
class _EditTargets:
    """Batch-wide edit targets resolved once, plus their preflight failures."""

    owner: User | None = None
    component: Component | None = None
    sprint: Sprint | None = None
    failures: list[StatusTransitionFailure] = field(default_factory=list)


_TARGET_SPECS: tuple[tuple[str, type[Any], str, str], ...] = (
    ("owner_id", User, "owner", "目标负责人不存在"),
    ("component_id", Component, "component", "目标组件不存在"),
    ("sprint_id", Sprint, "sprint", "目标迭代不存在"),
)


async def _resolve_edit_targets(db: AsyncSession, data: BulkEditRequest) -> _EditTargets:
    """Load the batch-wide targets and report each missing one once."""

    targets = _EditTargets()
    for attribute, model, slot, reason in _TARGET_SPECS:
        identifier = getattr(data, attribute)
        if identifier is None:
            continue
        entity = await db.get(model, identifier)
        if entity is None:
            targets.failures.append(_failure(data.ids[0], "not_found", reason))
        setattr(targets, slot, entity)
    return targets


async def _component_links(
    db: AsyncSession, ids: Sequence[uuid.UUID], component: Component | None
) -> set[tuple[uuid.UUID, uuid.UUID]]:
    """Existing (item, component) links for the batch's target component."""

    if component is None:
        return set()
    rows = await db.execute(
        select(WorkItemComponent.work_item_id, WorkItemComponent.component_id).where(
            WorkItemComponent.work_item_id.in_(list(ids)),
            WorkItemComponent.component_id == component.id,
        )
    )
    return {(row[0], row[1]) for row in rows.all()}


async def _load_edit_items(
    db: AsyncSession, ids: Sequence[uuid.UUID]
) -> tuple[list[WorkItem], dict[uuid.UUID, WorkItem]]:
    """Load the batch once, keeping caller order (labels eagerly loaded)."""

    result = await db.execute(
        select(WorkItem)
        .where(WorkItem.id.in_(list(ids)))
        .options(selectinload(WorkItem.labels))
    )
    by_id = {item.id: item for item in result.scalars().all()}
    return [by_id[item_id] for item_id in ids if item_id in by_id], by_id


async def _preflight_failures(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    data: BulkEditRequest,
    ids: Sequence[uuid.UUID],
    by_id: dict[uuid.UUID, WorkItem],
    ordered: Sequence[WorkItem],
    targets: _EditTargets,
    memberships: dict[uuid.UUID, list[tuple[uuid.UUID, SprintStatus]]],
) -> list[StatusTransitionFailure]:
    """Collect every preflight failure: targets, access, revision, sprint."""

    access_failures = await _batch_edit_access_failures(db, principal, ordered)
    failures = [*targets.failures, *access_failures.values()]
    expected_revisions = data.expected_revisions or {}
    for item_id in ids:
        if item_id in access_failures:
            continue
        failure = _item_preflight_failure(
            by_id.get(item_id),
            item_id,
            expected_revisions.get(item_id),
            targets.sprint,
            memberships,
        )
        if failure is not None:
            failures.append(failure)
    return failures


async def _apply_status_edit(
    db: AsyncSession, user: User, data: BulkEditRequest, ids: list[uuid.UUID]
) -> None:
    """Run the governed batch status transition and map its failures."""

    target_status = data.status
    if target_status is None:
        return
    try:
        await change_work_items_status(
            db,
            user,
            ids,
            getattr(target_status, "value", target_status),
            expected_revisions=data.expected_revisions,
        )
    except BatchStatusTransitionRejected as exc:
        raise BulkEditRejected(list(exc.failures)) from exc


@dataclass(slots=True)
class _EditContext:
    """Read-only inputs shared by the per-item plain-edit helpers."""

    targets: _EditTargets
    memberships: dict[uuid.UUID, list[tuple[uuid.UUID, SprintStatus]]]
    component_links: set[tuple[uuid.UUID, uuid.UUID]]
    label_plan: dict[uuid.UUID, list[str]]


def _apply_item_edits(
    db: AsyncSession, item: WorkItem, data: BulkEditRequest, context: _EditContext
) -> list[str]:
    """Apply the planned plain edits to one item and list changed fields."""

    targets = context.targets
    item_fields: list[str] = []
    if targets.owner is not None and item.owner_id != targets.owner.id:
        item.owner_id = targets.owner.id
        item_fields.append("owner_id")
    if data.priority is not None and item.priority != data.priority.value:
        item.priority = data.priority
        item_fields.append("priority")
    if item.id in context.label_plan:
        item_fields.append("labels")
    if targets.sprint is not None and not any(
        sprint_id == targets.sprint.id for sprint_id, _ in context.memberships.get(item.id, [])
    ):
        db.add(SprintItem(sprint_id=targets.sprint.id, work_item_id=item.id))
        item_fields.append("sprint_id")
    if targets.component is not None and (
        item.id,
        targets.component.id,
    ) not in context.component_links:
        db.add(WorkItemComponent(work_item_id=item.id, component_id=targets.component.id))
        item_fields.append("component_id")
    return item_fields


def _apply_plain_edits(
    db: AsyncSession, ordered: Sequence[WorkItem], data: BulkEditRequest, context: _EditContext
) -> dict[uuid.UUID, list[str]]:
    """Apply the non-status field edits and return changed fields per item."""

    changed: dict[uuid.UUID, list[str]] = {}
    for item in ordered:
        item_fields = _apply_item_edits(db, item, data, context)
        if item_fields:
            item.revision = item.revision + 1
            changed[item.id] = item_fields
    return changed


async def _persist_plain_edits(
    db: AsyncSession,
    ordered: Sequence[WorkItem],
    changed: dict[uuid.UUID, list[str]],
    label_plan: dict[uuid.UUID, list[str]],
) -> list[WorkItem]:
    """Flush the batch and reload changed rows with one query, not one per row.

    updated_at carries a server-side onupdate, so the flush writes a fresh
    timestamp and leaves that attribute expired. A single populate-existing
    SELECT restores every changed row (labels included) for response
    serialization instead of one db.refresh round trip per item.
    """

    for item in ordered:
        planned = label_plan.get(item.id)
        if planned is not None:
            await apply_labels(db, item, planned, project_id=item.project_id)
    await db.flush()
    if not changed:
        return list(ordered)
    result = await db.execute(
        select(WorkItem)
        .where(WorkItem.id.in_(list(changed)))
        .options(selectinload(WorkItem.labels))
        .execution_options(populate_existing=True)
    )
    fresh = {item.id: item for item in result.scalars().all()}
    return [fresh.get(item.id, item) for item in ordered]


async def _log_bulk_edit(
    db: AsyncSession,
    user: User,
    changed: dict[uuid.UUID, list[str]],
    operations: Sequence[str],
) -> None:
    """Record the governed bulk-edit audit entry."""

    await AuditService.log_work_item_mutation(
        db,
        user_id=user.id,
        action="work_item.bulk_edit",
        entity_id="bulk",
        entrypoint="http",
        changed_fields=sorted({name for fields in changed.values() for name in fields}),
        extra={
            "item_count": len(changed),
            "item_ids": [str(item_id) for item_id in changed],
            "operations": list(operations),
        },
    )


async def bulk_edit_work_items(
    db: AsyncSession,
    user: User,
    data: BulkEditRequest,
) -> list[WorkItem]:
    """JR-U07: atomic bulk edit - everything succeeds or nothing changes.

    A full per-item preflight (existence, permission, expected revision,
    referential integrity) runs before any write. status reuses the governed
    batch transition path (JR-W02); the remaining fields are plain attribute
    edits with a single revision bump per changed item. Failures are returned
    per item as StatusTransitionFailure rows.

    Project-level access is checked once per distinct project and row
    timestamps are refreshed with one statement, so a batch pays one access
    check and one timestamp write per batch instead of one per item.
    """

    operations = _requested_operations(data)
    if not operations:
        raise BulkEditRejected(
            [_failure(data.ids[0], "invalid_transition", "批量编辑至少需要一个编辑操作")]
        )

    ids = list(dict.fromkeys(data.ids))
    principal = WorkItemPrincipal.from_request(user)
    targets = await _resolve_edit_targets(db, data)
    ordered, by_id = await _load_edit_items(db, ids)
    memberships = await _existing_sprint_memberships(db, ids) if targets.sprint else {}

    failures = await _preflight_failures(
        db, principal, data, ids, by_id, ordered, targets, memberships
    )
    if failures:
        raise BulkEditRejected(failures)

    # Writes: governed status path first, then the plain field edits.
    if data.status is not None:
        await _apply_status_edit(db, user, data, ids)
    context = _EditContext(
        targets=targets,
        memberships=memberships,
        component_links=await _component_links(db, ids, targets.component),
        label_plan=_batch_label_plan(ordered, data.labels_add, data.labels_remove),
    )
    changed = _apply_plain_edits(db, ordered, data, context)
    ordered = await _persist_plain_edits(db, ordered, changed, context.label_plan)
    if changed:
        await _log_bulk_edit(db, user, changed, operations)
    return ordered
