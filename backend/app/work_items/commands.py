"""Governed write use cases for Work Items.

Creation (and later: updates, assignments, transitions) flows through these
commands so every entry point — Web router, MCP tools, built-in agents —
applies the same permission, owner, association, and audit rules. Commands
flush their writes; the caller owns the transaction boundary.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.mentions.service import notify_new_mentions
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
from app.work_items.ranking import backfill_rank_at, increment, midpoint
from app.work_items.schemas import WorkItemCreate, WorkItemUpdate
from app.work_items.status import (
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
    change_work_item_status,
)
from app.workflows.statuses import ensure_status_is_active, status_category_for


async def assign_backlog_tail_rank(
    db: AsyncSession, work_item: WorkItem, project_id: uuid.UUID | None
) -> None:
    """JR-M04: place a newly created project item at the backlog tail."""

    await assign_backlog_tail_ranks(db, [work_item], project_id)


async def assign_backlog_tail_ranks(
    db: AsyncSession,
    work_items: Sequence[WorkItem],
    project_id: uuid.UUID | None,
) -> None:
    """JR-M04: append a batch of project items at the backlog tail.

    The current max rank is read once and successors are computed in
    memory: inside a bulk import the pending items are not flushed yet,
    so a per-item ``max(rank)`` query would hand every row the same tail
    rank. Concurrent creators are serialized by the project-row lock
    taken by the number allocation (UPDATE ... RETURNING) that precedes
    this call on every project-scoped creation path, so the max-rank
    read cannot race; the (project_id, rank) unique constraint backstops
    it anyway.
    """

    if project_id is None or not work_items:
        return
    max_rank = (
        await db.execute(
            select(func.max(WorkItem.rank)).where(WorkItem.project_id == project_id)
        )
    ).scalar_one()
    rank = max_rank or ""
    for work_item in work_items:
        rank = increment(rank)
        work_item.rank = rank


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
        milestone_id=data.milestone_id,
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
    await ensure_status_is_active(db, data.project_id, create_status)
    if (
        await status_category_for(db, data.project_id, create_status)
    ) == "done" and not work_item.resolution:
        # JR-M03: entering the done class at creation defaults resolution.
        work_item.resolution = WorkItemResolution.done.value
    if data.project_id:
        # JR-M01: project-scoped number in the same transaction (UPDATE
        # ... RETURNING serializes concurrent creators; a rollback of this
        # transaction also rolls back the counter bump, leaving no gap).
        work_item.number = await allocate_work_item_number(db, data.project_id)
        # JR-M04: new items land at the backlog tail.
        await assign_backlog_tail_rank(db, work_item, data.project_id)
    db.add(work_item)
    await db.flush()
    await db.refresh(work_item)
    if labels_input and data.project_id:
        await apply_labels(db, work_item, labels_input, project_id=data.project_id)

    # JR-U08: the reporter auto-watches the item they created; an initial
    # owner auto-watches too and hears about later changes.
    from app.notifications.work_item_events import ensure_watch

    if work_item.reporter_id is not None:
        await ensure_watch(db, work_item.reporter_id, work_item.id)
    if work_item.owner_id is not None:
        await ensure_watch(db, work_item.owner_id, work_item.id)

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

    # JR-U10: durable project-stream event for live board/backlog updates.
    from app.events.project_stream import append_project_event

    await append_project_event(
        db,
        project_id=work_item.project_id,
        user_id=principal.user.id,
        action="work_item.create",
        entity_type="work_item",
        entity_id=work_item.id,
        entity_title=work_item.title,
    )
    if work_item.project_id is not None:
        from app.automations.ai_drafts import enqueue_work_item_automation

        await enqueue_work_item_automation(
            db,
            project_id=work_item.project_id,
            work_item_id=work_item.id,
            revision=work_item.revision,
            trigger="work_item_created",
            entrypoint=entrypoint,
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
    new_number = (
        await allocate_work_item_number(db, target_project_id)
        if target_project_id is not None
        else None
    )
    # project_id and number must land in ONE statement: the fresh number can
    # equal a number the old project already uses, so writing them separately
    # (the ORM used to flush number first) trips uq_work_item_project_number.
    # synchronize_session=False keeps the in-session row untouched, so the
    # caller's field diff still sees project_id as a change and audits it.
    await db.execute(
        update(WorkItem)
        .where(WorkItem.id == work_item.id)
        .values(project_id=target_project_id, number=new_number)
        .execution_options(synchronize_session=False)
    )


async def _neighbor_rank(
    db: AsyncSession, project_id: uuid.UUID, anchor_rank: str, *, after: bool
) -> str | None:
    """JR-M04: the rank adjacent to ``anchor_rank`` on the given side."""

    comparison = WorkItem.rank > anchor_rank if after else WorkItem.rank < anchor_rank
    result = await db.execute(
        select(WorkItem.rank)
        .where(WorkItem.project_id == project_id, comparison)
        .order_by(WorkItem.rank.desc() if after is False else WorkItem.rank.asc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _rebalance_project_ranks(db: AsyncSession, project_id: uuid.UUID) -> None:
    """JR-M04: rewrite the project's ranks as fixed-width sequence ranks.

    Triggered when a midpoint would breach the length budget (or when no
    gap is left); keeps every rank short without touching ordering
    (rank, created_at, id is the stable fallback order).
    """

    result = await db.execute(
        select(WorkItem.id)
        .where(WorkItem.project_id == project_id)
        .order_by(
            WorkItem.rank.asc().nulls_last(),
            WorkItem.created_at.asc(),
            WorkItem.id.asc(),
        )
    )
    for index, (work_item_id,) in enumerate(result.all()):
        # Two passes: a temporary out-of-alphabet prefix guarantees every
        # intermediate rank is unique (uq_work_item_project_rank) even when
        # the rebalance shifts items onto ranks that are still occupied.
        await db.execute(
            update(WorkItem)
            .where(WorkItem.id == work_item_id)
            .values(rank=f"~{backfill_rank_at(index)}")
        )
    await db.flush()
    result = await db.execute(
        select(WorkItem.id, WorkItem.rank)
        .where(WorkItem.project_id == project_id)
        .order_by(WorkItem.rank.asc())
    )
    for work_item_id, rank in result.all():
        await db.execute(
            update(WorkItem)
            .where(WorkItem.id == work_item_id)
            .values(rank=rank[1:])
        )
    await db.flush()


async def rank_work_item(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
    *,
    before_id: uuid.UUID | None = None,
    after_id: uuid.UUID | None = None,
    expected_revision: int | None = None,
    entrypoint: str = "http",
) -> WorkItem:
    """JR-M04: place an item between two neighbours via fractional rank.

    Exactly one of ``before_id`` / ``after_id`` anchors the position. The
    write is a single compare-and-set on (id, expected_revision) so stale
    placements fail instead of clobbering concurrent changes; whenever the
    base62 midpoint would exceed the length budget, the project is
    rebalanced first and the placement recomputed once.
    """

    if (before_id is None) == (after_id is None):
        raise WorkItemStatusRejected(
            "before_id 与 after_id 必须二选一"
        )
    work_item = await get_visible_work_item(
        db, principal, work_item_id, PermissionAction.edit
    )
    if work_item.project_id is None:
        raise WorkItemStatusRejected("事项不属于项目，无法参与项目排序")
    project_id = work_item.project_id

    anchor_id = before_id or after_id
    assert anchor_id is not None
    anchor = await db.get(WorkItem, anchor_id)
    if anchor is None:
        raise WorkItemStatusNotFound(anchor_id)
    if anchor.project_id != project_id:
        raise WorkItemStatusRejected("排序参照事项与事项不属于同一项目")

    before_revision = work_item.revision
    new_rank = await _compute_rank(
        db,
        project_id,
        anchor_id=anchor_id,
        use_before=before_id is not None,
    )

    guard_revision = (
        expected_revision if expected_revision is not None else work_item.revision
    )
    try:
        result = await db.execute(
            update(WorkItem)
            .where(WorkItem.id == work_item.id, WorkItem.revision == guard_revision)
            .values(rank=new_rank, revision=WorkItem.revision + 1)
            .returning(WorkItem.id)
        )
    except IntegrityError as exc:
        # uq_work_item_project_rank: a concurrent placement took this gap
        # first — surface it as the same 409 the CAS produces.
        await db.rollback()
        raise WorkItemStatusConflict(work_item.id) from exc
    if result.scalar_one_or_none() is None:
        raise WorkItemStatusConflict(work_item_id)
    await db.refresh(work_item)

    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="work_item.rank",
        entity_id=str(work_item.id),
        entrypoint=entrypoint,
        from_status=work_item.status,
        to_status=work_item.status,
        before_revision=before_revision,
        after_revision=work_item.revision,
        changed_fields=["rank"],
        extra={
            "before_id": str(before_id) if before_id else None,
            "after_id": str(after_id) if after_id else None,
        },
        actor_type=principal.user.actor_type,
    )

    # JR-U10: durable project-stream event so other clients reorder live.
    from app.events.project_stream import append_project_event

    await append_project_event(
        db,
        project_id=work_item.project_id,
        user_id=principal.user.id,
        action="work_item.rank",
        entity_type="work_item",
        entity_id=work_item.id,
        entity_title=work_item.title,
    )
    if work_item.project_id is not None:
        from app.automations.ai_drafts import enqueue_work_item_automation

        await enqueue_work_item_automation(
            db,
            project_id=work_item.project_id,
            work_item_id=work_item.id,
            revision=work_item.revision,
            trigger="work_item_updated",
            entrypoint=entrypoint,
        )
    return work_item


async def _compute_rank(
    db: AsyncSession,
    project_id: uuid.UUID,
    *,
    anchor_id: uuid.UUID,
    use_before: bool,
) -> str:
    """Midpoint against the anchor's live neighbours; rebalance + retry once.

    The anchor rank is re-read from the database on every attempt: the
    rebalance fallback rewrites the whole project, so ranks captured
    before it are stale.
    """

    for attempt in (1, 2):
        anchor_rank = (
            await db.execute(select(WorkItem.rank).where(WorkItem.id == anchor_id))
        ).scalar_one()
        if anchor_rank is None:
            # Unranked anchor (created by an out-of-scope path): normalise
            # the project first so the anchor has a place in the order.
            if attempt == 2:
                raise WorkItemStatusRejected("排序参照事项无法参与排序")
            await _rebalance_project_ranks(db, project_id)
            continue
        if use_before:
            prev_rank = await _neighbor_rank(db, project_id, anchor_rank, after=False)
            after_bound: str | None = anchor_rank
        else:
            prev_rank = anchor_rank
            after_bound = await _neighbor_rank(
                db, project_id, anchor_rank, after=True
            )
        try:
            return midpoint(prev_rank, after_bound)
        except ValueError:
            # Budget exhausted or degenerate pair: normalise the whole
            # project and recompute against the fresh (short) ranks.
            if attempt == 2:
                raise
            await _rebalance_project_ranks(db, project_id)
    raise AssertionError("unreachable")


def _ensure_date_range(update_data: dict[str, Any], work_item: WorkItem) -> None:
    """Reject a window whose effective start date lands after its due date."""
    effective_start_date = update_data.get("start_date", work_item.start_date)
    effective_due_date = update_data.get("due_date", work_item.due_date)
    if (
        effective_start_date is not None
        and effective_due_date is not None
        and effective_start_date > effective_due_date
    ):
        raise HTTPException(status_code=422, detail="开始日期不能晚于截止日期")


async def _apply_project_move(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    update_data: dict[str, Any],
) -> None:
    """Authorize a project migration and re-key the item for its target."""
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


async def _ensure_effective_associations(
    db: AsyncSession,
    work_item: WorkItem,
    update_data: dict[str, Any],
    target_project_id: uuid.UUID | None,
) -> None:
    """Validate the effective repository, owner, associations and hierarchy."""
    if "target_repository_id" in update_data and update_data["target_repository_id"]:
        await ensure_repository_in_project(
            db, update_data["target_repository_id"], target_project_id
        )
    if "owner_id" in update_data:
        await ensure_work_item_owner(db, update_data["owner_id"], target_project_id)
    if any(
        key in update_data
        for key in ("parent_id", "team_id", "portfolio_id", "milestone_id", "project_id")
    ):
        await ensure_work_item_associations(
            db,
            project_id=target_project_id,
            portfolio_id=update_data.get("portfolio_id", work_item.portfolio_id),
            team_id=update_data.get("team_id", work_item.team_id),
            parent_id=update_data.get("parent_id", work_item.parent_id),
            milestone_id=update_data.get("milestone_id", work_item.milestone_id),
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


async def _notify_watchers_and_assignee(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    *,
    previous_owner_id: uuid.UUID | None,
    mentioned_new: set[uuid.UUID],
    target_project_id: uuid.UUID | None,
    status_changed: bool,
    before_status: str,
    field_changes: dict[str, Any],
    labels_input: list[str] | None,
) -> None:
    """JR-U08: assignment notification + merged status-change notification.

    Per the event catalog, watchers hear about status changes only — a
    plain field edit (title/description/labels…) produces no watcher
    notification, so the U02 mention contract stays intact.
    """
    from app.notifications.work_item_events import (
        ensure_watch,
        notify_users,
        notify_watchers_of_changes,
    )

    # JR-U08: freshly mentioned users auto-watch the item they were pulled
    # into (same rule as commenters/reporters/assignees).
    for mentioned_id in sorted(mentioned_new, key=str):
        await ensure_watch(db, mentioned_id, work_item.id)

    if work_item.owner_id and work_item.owner_id != previous_owner_id:
        await ensure_watch(db, work_item.owner_id, work_item.id)
        actor_name = (
            getattr(principal.user, "full_name", None)
            or getattr(principal.user, "username", "有人")
        )
        await notify_users(
            db,
            project_id=target_project_id,
            event_type="work_item.assigned",
            actor=principal.user,
            recipient_ids={work_item.owner_id},
            title_for=lambda uid: f"{actor_name} 指派了你",
            message_for=lambda uid: f"{actor_name} 将「{work_item.title}」指派给你",
            related_entity_type="work_item",
            related_entity_id=work_item.id,
            email_prefix="任务指派",
            email_link=f"/browse/{work_item.key}",
        )
    changes: list[str] = []
    if status_changed:
        changes.append(f"状态 {before_status} → {work_item.status}")
        newly_assigned = (
            work_item.owner_id
            if work_item.owner_id and work_item.owner_id != previous_owner_id
            else None
        )
        if newly_assigned:
            changes.append("负责人变更")
        # Same-transaction field edits ride the status-change message so one
        # write produces exactly one notification (merge rule).
        for field in sorted(set(field_changes) - {"description", "owner_id", "status"}):
            changes.append(f"更新 {field}")
        if labels_input is not None:
            changes.append("更新 labels")
        await notify_watchers_of_changes(
            db,
            work_item=work_item,
            actor=principal.user,
            event_type="work_item.status_changed",
            changes=changes,
            # Freshly mentioned users already got the mention notification;
            # the newly assigned owner already got the assignment one.
            exclude_ids=mentioned_new | ({newly_assigned} if newly_assigned else set()),
            email_prefix="事项更新",
        )


def _ensure_acceptance_entry_ids(update_data: dict[str, Any]) -> None:
    """Normalize acceptance entries: entries without a stable id get one."""
    if "acceptance_items" in update_data and update_data["acceptance_items"]:
        for entry in update_data["acceptance_items"]:
            if isinstance(entry, dict) and not entry.get("id"):
                entry["id"] = uuid.uuid4().hex


async def _apply_field_changes(
    db: AsyncSession,
    work_item: WorkItem,
    *,
    work_item_id: uuid.UUID,
    field_changes: dict[str, Any],
    status_changed: bool,
    expected_revision: int | None,
) -> None:
    """Write the field columns, riding the status CAS or running their own."""
    if not field_changes:
        return
    if status_changed:
        for field, value in field_changes.items():
            setattr(work_item, field, value)
        await db.flush()
        await db.refresh(work_item)
        return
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


async def _notify_new_mentions_for_description(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    *,
    previous_description: str | None,
    target_project_id: uuid.UUID | None,
    field_changes: dict[str, Any],
    work_item_id: uuid.UUID,
) -> set[uuid.UUID]:
    """JR-U02: description edits notify newly mentioned project members only."""
    mentioned_new: set[uuid.UUID] = set()
    if "description" not in field_changes or target_project_id is None:
        return mentioned_new
    from app.mentions.service import resolve_project_mention_ids

    old_mention_ids = await resolve_project_mention_ids(
        db, previous_description, target_project_id
    )
    mentioned_new = (
        await resolve_project_mention_ids(db, work_item.description, target_project_id)
        - old_mention_ids
    )
    await notify_new_mentions(
        db,
        project_id=target_project_id,
        old_text=previous_description or "",
        new_text=work_item.description or "",
        actor=principal.user,
        entity_label=f"事项 {work_item.key or work_item_id}",
        related_entity_type="work_item",
        related_entity_id=work_item.id,
    )
    return mentioned_new


async def _log_update_audit(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    *,
    work_item_id: uuid.UUID,
    entrypoint: str,
    status_changed: bool,
    before_status: str,
    before_revision: int,
    field_changes: dict[str, Any],
    labels_input: list[str] | None,
) -> None:
    """Record the single audit entry covering this logical modification."""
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


async def _append_update_stream_event(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    *,
    status_changed: bool,
) -> None:
    """JR-U10: durable project-stream event for live board/backlog updates."""
    from app.events.project_stream import append_project_event

    await append_project_event(
        db,
        project_id=work_item.project_id,
        user_id=principal.user.id,
        action="work_item.status_change" if status_changed else "work_item.update",
        entity_type="work_item",
        entity_id=work_item.id,
        entity_title=work_item.title,
    )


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
    # JR-U02: capture the pre-edit description so mention notifications can
    # diff old vs new mention sets after the write.
    previous_description = work_item.description
    update_data: dict[str, Any] = data.model_dump(exclude_unset=True)
    if not update_data:
        return work_item

    _ensure_date_range(update_data, work_item)

    requested_status = update_data.pop("status", None)
    expected_revision = update_data.pop("expected_revision", None)
    # JR-M03: labels are associations, not columns — popped before the
    # field_changes comparison and applied after the column write.
    labels_input = update_data.pop("labels", None)

    # Project migration: the target project must allow the move and the
    # owner/association rules re-apply against the effective project.
    target_project_id = update_data.get("project_id", work_item.project_id)
    await _apply_project_move(db, principal, work_item, update_data)
    await _ensure_effective_associations(
        db, work_item, update_data, target_project_id
    )

    _ensure_acceptance_entry_ids(update_data)

    new_status = getattr(requested_status, "value", requested_status)
    status_changed = (
        requested_status is not None and new_status != work_item.status
    )
    if (
        status_changed
        and await status_category_for(db, target_project_id, new_status) != "done"
    ):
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
    previous_owner_id: uuid.UUID | None = work_item.owner_id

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

    await _apply_field_changes(
        db,
        work_item,
        work_item_id=work_item_id,
        field_changes=field_changes,
        status_changed=status_changed,
        expected_revision=expected_revision,
    )

    # JR-M03: replace-all label write rides the same transaction/audit as
    # the rest of the change (only when the caller passed the key).
    if labels_input is not None and target_project_id is not None:
        await apply_labels(db, work_item, labels_input, project_id=target_project_id)

    mentioned_new = await _notify_new_mentions_for_description(
        db,
        principal,
        work_item,
        previous_description=previous_description,
        target_project_id=target_project_id,
        field_changes=field_changes,
        work_item_id=work_item_id,
    )

    # One logical modification, one audit: the combined field+status change
    # records a single structured entry covering both aspects.
    await _log_update_audit(
        db,
        principal,
        work_item,
        work_item_id=work_item_id,
        entrypoint=entrypoint,
        status_changed=status_changed,
        before_status=before_status,
        before_revision=before_revision,
        field_changes=field_changes,
        labels_input=labels_input,
    )

    await _notify_watchers_and_assignee(
        db,
        principal,
        work_item,
        previous_owner_id=previous_owner_id,
        mentioned_new=mentioned_new,
        target_project_id=target_project_id,
        status_changed=status_changed,
        before_status=before_status,
        field_changes=field_changes,
        labels_input=labels_input,
    )

    # JR-U10: durable project-stream event for live board/backlog updates.
    await _append_update_stream_event(
        db, principal, work_item, status_changed=status_changed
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
