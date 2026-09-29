"""Governed write use cases for Work Items.

Creation (and later: updates, assignments, transitions) flows through these
commands so every entry point — Web router, MCP tools, built-in agents —
applies the same permission, owner, association, and audit rules. Commands
flush their writes; the caller owns the transaction boundary.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.repository import Repository
from app.models.work_item import WorkItem, WorkItemResolution
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_associations,
    ensure_work_item_owner,
    get_visible_work_item,
)
from app.work_items.hierarchy import validate_type_hierarchy
from app.work_items.keys import allocate_work_item_number, record_key_alias
from app.work_items.labels import apply_labels
from app.work_items.schemas import WorkItemCreate, WorkItemUpdate
from app.work_items.status import (
    DONE_CLASS_STATUSES,
    WorkItemStatusConflict,
    WorkItemStatusRejected,
    change_work_item_status,
)


async def create_work_item(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    data: WorkItemCreate,
    *,
    entrypoint: str = "http",
) -> WorkItem:
    """Create one work item under the governed rules.

    Validates project create permission, owner eligibility, and association
    coherence; inserts the item with the acting identity as reporter; and
    writes the creation audit entry in the same transaction. The caller
    commits on success — an audit failure aborts the whole write.
    """
    if data.project_id:
        await ensure_project_permission(
            db, principal.user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    await ensure_work_item_owner(db, data.owner_id, data.project_id)
    await ensure_work_item_associations(
        db,
        project_id=data.project_id,
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        parent_id=data.parent_id,
    )
    # JR-M02: epic/story/subtask hierarchy rules apply on every write path.
    await validate_type_hierarchy(
        db,
        item_type=getattr(data.type, "value", data.type),
        parent_id=data.parent_id,
        project_id=data.project_id,
    )

    create_data = data.model_dump()
    # JR-M03: labels are associations, not columns — applied after the insert.
    labels_input = create_data.pop("labels", None)
    work_item = WorkItem(**create_data, reporter_id=principal.user.id)
    create_status = getattr(data.status, "value", data.status)
    if create_status in DONE_CLASS_STATUSES and not work_item.resolution:
        # JR-M03: entering the done class at creation defaults resolution.
        work_item.resolution = WorkItemResolution.done.value
    if data.project_id:
        # JR-M01: project-scoped number in the same transaction (UPDATE
        # ... RETURNING serializes concurrent creators; a rollback of this
        # transaction also rolls back the counter bump, leaving no gap).
        work_item.number = await allocate_work_item_number(db, data.project_id)
    db.add(work_item)
    await db.flush()
    await db.refresh(work_item)
    if labels_input and data.project_id:
        await apply_labels(db, work_item, labels_input, project_id=data.project_id)

    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="work_item.create",
        entity_id=str(work_item.id),
        entrypoint=entrypoint,
        to_status=work_item.status,
        after_revision=work_item.revision,
        changed_fields=sorted(data.model_dump().keys()),
        extra={
            "title": work_item.title,
            "project_id": str(work_item.project_id) if work_item.project_id else None,
            "owner_id": str(work_item.owner_id) if work_item.owner_id else None,
        },
        actor_type=principal.user.actor_type,
    )
    return work_item


async def _rekey_for_project_move(
    db: AsyncSession, work_item: WorkItem, target_project_id: uuid.UUID | None
) -> None:
    """JR-M01: hand out a fresh number when an item changes project.

    The key the item carried under its current project is recorded as a
    ``work_item_key_aliases`` row (idempotent) so ``GET
    /work-items/by-key/{key}`` keeps resolving it to this item; the number
    itself is cleared so the target-project allocation below cannot
    collide with ``uq_work_item_project_number``. Items without a project
    (or without a number yet) just draw a number if they gain one.
    Called in the same transaction as the project_id field write.
    """

    old_key = work_item.key
    if work_item.project_id is not None and work_item.number is not None:
        if old_key is not None:
            await record_key_alias(db, work_item.id, old_key)
        work_item.number = None
    if target_project_id is not None:
        work_item.number = await allocate_work_item_number(db, target_project_id)


async def update_work_item(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
    data: WorkItemUpdate,
    *,
    entrypoint: str = "http",
) -> WorkItem:
    """Apply any field/status update under the governed rules.

    Every accepted mutation bumps ``revision`` exactly once: a mixed
    status+fields request rides the status transition's compare-and-set, a
    fields-only request runs its own CAS. A stale ``expected_revision``
    (or a stale read when the caller omits it) fails with
    ``WorkItemStatusConflict`` before any field is written. Requests that
    change nothing keep the revision untouched.
    """
    work_item = await get_visible_work_item(
        db, principal, work_item_id, PermissionAction.edit
    )
    update_data: dict[str, Any] = data.model_dump(exclude_unset=True)
    if not update_data:
        return work_item

    requested_status = update_data.pop("status", None)
    expected_revision = update_data.pop("expected_revision", None)
    # JR-M03: labels are associations, not columns — popped before the
    # field_changes comparison and applied after the column write.
    labels_input = update_data.pop("labels", None)

    # Project migration: the target project must allow the move and the
    # owner/association rules re-apply against the effective project.
    target_project_id = update_data.get("project_id", work_item.project_id)
    if (
        "project_id" in update_data
        and update_data["project_id"] != work_item.project_id
    ):
        await ensure_project_permission(
            db, principal.user, update_data["project_id"],
            PermissionResource.work_items, PermissionAction.edit,
        )
        # JR-M01: the old key keeps resolving via work_item_key_aliases and
        # the item draws a fresh number in the target project — same
        # transaction as the project_id field write below.
        await _rekey_for_project_move(db, work_item, update_data["project_id"])
    if "target_repository_id" in update_data and update_data["target_repository_id"]:
        await ensure_repository_in_project(
            db, update_data["target_repository_id"], target_project_id
        )
    if "owner_id" in update_data:
        await ensure_work_item_owner(db, update_data["owner_id"], target_project_id)
    if any(k in update_data for k in ("parent_id", "team_id", "portfolio_id")):
        await ensure_work_item_associations(
            db,
            project_id=target_project_id,
            portfolio_id=update_data.get("portfolio_id", work_item.portfolio_id),
            team_id=update_data.get("team_id", work_item.team_id),
            parent_id=update_data.get("parent_id", work_item.parent_id),
            work_item_id=work_item.id,
        )
    # JR-M02: re-validate the hierarchy against the effective type/parent
    # whenever either changes — changing the type can violate rules even
    # when the parent stays the same, and vice versa.
    if "type" in update_data or "parent_id" in update_data:
        effective_type = update_data.get("type", work_item.type)
        await validate_type_hierarchy(
            db,
            item_type=getattr(effective_type, "value", effective_type),
            parent_id=update_data.get("parent_id", work_item.parent_id),
            project_id=target_project_id,
            work_item_id=work_item.id,
        )

    # Normalize acceptance entries: entries without a stable id get one.
    if "acceptance_items" in update_data and update_data["acceptance_items"]:
        for entry in update_data["acceptance_items"]:
            if isinstance(entry, dict) and not entry.get("id"):
                entry["id"] = uuid.uuid4().hex

    new_status = getattr(requested_status, "value", requested_status)
    status_changed = (
        requested_status is not None and new_status != work_item.status
    )
    if status_changed and new_status not in DONE_CLASS_STATUSES:
        # JR-M03: leaving the done class always clears the resolution — an
        # explicit value sent alongside a leaving transition is dropped.
        update_data.pop("resolution", None)
    field_changes: dict[str, Any] = {
        field: converted
        for field, value in update_data.items()
        if (converted := getattr(value, "value", value)) != getattr(work_item, field)
    }

    if not status_changed and not field_changes and labels_input is None:
        return work_item

    before_status: str = work_item.status
    before_revision: int = work_item.revision

    if status_changed:
        try:
            work_item = await change_work_item_status(
                db,
                principal.user,
                work_item_id,
                new_status,
                expected_revision=expected_revision,
                work_item=work_item,
                check_permission=False,
                audit=False,
            )
        except WorkItemStatusRejected as exc:
            raise WorkItemStatusRejected(str(exc)) from exc
        # The status CAS consumed the single revision bump; fields ride along.

    if field_changes:
        if status_changed:
            for field, value in field_changes.items():
                setattr(work_item, field, value)
            await db.flush()
            await db.refresh(work_item)
        else:
            # Fields-only: compare-and-set against the expected revision (or
            # the one we read, for legacy callers that omit it) so a stale
            # writer fails instead of clobbering concurrent changes.
            guard_revision = (
                expected_revision
                if expected_revision is not None
                else work_item.revision
            )
            result = await db.execute(
                update(WorkItem)
                .where(
                    WorkItem.id == work_item_id,
                    WorkItem.revision == guard_revision,
                )
                .values(**field_changes, revision=WorkItem.revision + 1)
                .returning(WorkItem.id)
            )
            if result.scalar_one_or_none() is None:
                raise WorkItemStatusConflict(work_item_id)
            await db.refresh(work_item)

    # JR-M03: replace-all label write rides the same transaction/audit as
    # the rest of the change (only when the caller passed the key).
    if labels_input is not None and target_project_id is not None:
        await apply_labels(db, work_item, labels_input, project_id=target_project_id)

    # One logical modification, one audit: the combined field+status change
    # records a single structured entry covering both aspects.
    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="work_item.status_change" if status_changed else "work_item.update",
        entity_id=str(work_item_id),
        entrypoint=entrypoint,
        from_status=before_status,
        to_status=work_item.status,
        before_revision=before_revision,
        after_revision=work_item.revision,
        changed_fields=sorted(
            set(field_changes) | ({"labels"} if labels_input is not None else set())
        ),
        actor_type=principal.user.actor_type,
    )
    return work_item


async def ensure_repository_in_project(
    db: AsyncSession, repository_id: uuid.UUID, project_id: uuid.UUID | None
) -> None:
    """A brief may only target a repository inside the item's own project."""
    from fastapi import HTTPException as _HTTPException

    repo = await db.get(Repository, repository_id)
    if repo is None:
        raise _HTTPException(status_code=422, detail="目标仓库不存在")
    if project_id is None or repo.project_id != project_id:
        raise _HTTPException(status_code=422, detail="目标仓库不属于该项目")


def missing_execution_requirements(item: WorkItem) -> list[str]:
    """What an execution launch still needs before starting (R05/R20).

    Early ideas may omit all of it; only a launch attempt is refused with
    this list.
    """
    missing: list[str] = []
    if not item.target_repository_id:
        missing.append("target_repository")
    if not item.owner_id:
        missing.append("owner")
    if not item.acceptance_items:
        missing.append("acceptance_items")
    return missing
