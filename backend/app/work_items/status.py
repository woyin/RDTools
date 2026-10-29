"""Use cases for governed Work Item status transitions.

The router exposes several historical endpoints for changing a status.  This
module is the single write boundary shared by those endpoints so that
permission checks, workflow validation, and optimistic concurrency cannot
drift apart again.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, status as http_status
from sqlalchemy import and_, case, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.core.permissions import _default_allowed, ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.project import Project
from app.models.team import MemberRole, ProjectMember
from app.models.user import User, UserRole
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.models.workflow_status import WorkflowStatus
from app.models.work_item import WorkItem, WorkItemLink
from app.work_items.categories import STATUS_CATEGORIES, statuses_in_category
from app.work_items.service import ALLOWED_TRANSITIONS, ensure_configured_status_transition
from app.workflows.statuses import ensure_status_is_active, status_category_for


StatusFailureCode = Literal["not_found", "invalid_transition", "revision_conflict"]

# JR-W01: done-class statuses derive from the status categories —
# lifecycle meaning lives in app/work_items/categories.py, not in names.
DONE_CLASS_STATUSES = statuses_in_category("done")


@dataclass(frozen=True, slots=True)
class StatusTransitionFailure:
    """A safe, item-scoped explanation that can be returned to a caller."""

    work_item_id: uuid.UUID
    code: StatusFailureCode
    reason: str


class WorkItemStatusNotFound(LookupError):
    """Raised when a single status target no longer exists."""


class WorkItemStatusConflict(RuntimeError):
    """Raised when a single status update has a stale expected revision."""


class WorkItemStatusRejected(ValueError):
    """Raised when a single status update violates the configured workflow."""


class BatchStatusTransitionRejected(ValueError):
    """Raised after a batch preflight found one or more safe failures."""

    def __init__(self, failures: list[StatusTransitionFailure]):
        self.failures = tuple(failures)
        super().__init__("批量事项状态流转未通过全部校验")

    @property
    def has_revision_conflict(self) -> bool:
        return any(failure.code == "revision_conflict" for failure in self.failures)


async def change_work_item_status(
    db: AsyncSession,
    user: User,
    work_item_id: uuid.UUID,
    next_status: str,
    *,
    expected_revision: int | None = None,
    work_item: WorkItem | None = None,
    check_permission: bool = True,
    entrypoint: str = "http",
    audit: bool = True,
    actor_type: str | None = None,
) -> WorkItem:
    """Change one status with workflow and optimistic-concurrency checks.

    ``audit`` stays True for direct entry points (Web PATCH, MCP, agent);
    internal callers that wrap the transition inside one larger logical
    mutation (``commands.update_work_item``) suppress it and emit the single
    audit for the combined change themselves.
    """

    work_item = await _load_item_for_status_change(db, work_item_id, work_item)

    if check_permission:
        await ensure_work_item_status_permission(db, user, work_item)

    before_status = work_item.status
    before_revision = work_item.revision

    next_category = await _ensure_transition_allowed(db, work_item, next_status)

    conditions = [WorkItem.id == work_item_id]
    if expected_revision is not None:
        conditions.append(WorkItem.revision == expected_revision)

    resolution_values = _resolution_values(work_item, next_category)
    updated = await _apply_status_update(
        db,
        work_item,
        conditions=conditions,
        next_status=next_status,
        resolution_values=resolution_values,
    )
    if updated is None:
        if expected_revision is not None:
            raise WorkItemStatusConflict(work_item_id)
        raise WorkItemStatusNotFound(work_item_id)

    if audit:
        await _record_direct_status_change(
            db,
            user,
            work_item,
            work_item_id=work_item_id,
            before_status=before_status,
            before_revision=before_revision,
            next_status=next_status,
            entrypoint=entrypoint,
            actor_type=actor_type,
        )
    return updated


async def _load_item_for_status_change(
    db: AsyncSession, work_item_id: uuid.UUID, work_item: WorkItem | None
) -> WorkItem:
    """Return the target item, loading it by id when the caller did not."""
    if work_item is None:
        result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
        work_item = result.scalar_one_or_none()
    if work_item is None:
        raise WorkItemStatusNotFound(work_item_id)
    return work_item


async def _ensure_transition_allowed(
    db: AsyncSession, work_item: WorkItem, next_status: str
) -> str | None:
    """Run the activation, blocker and workflow checks for one transition.

    Returns the status category of `next_status` so the caller can apply the
    resolution rule without resolving it twice.
    """
    try:
        await ensure_status_is_active(db, work_item.project_id, next_status)
    except HTTPException as exc:
        raise WorkItemStatusRejected(str(exc.detail)) from exc

    next_category = await status_category_for(db, work_item.project_id, next_status)

    if next_category in {"in_progress", "done"}:
        blocked = await _items_with_open_blockers(db, [work_item])
        if work_item.id in blocked:
            raise WorkItemStatusRejected("存在未完成的前置事项")

    try:
        await ensure_configured_status_transition(
            db,
            work_item.project_id,
            work_item.team_id,
            work_item.status,
            next_status,
        )
    except ValueError as exc:
        raise WorkItemStatusRejected(str(exc)) from exc
    return next_category


def _resolution_values(
    work_item: WorkItem, next_category: str | None
) -> dict[str, str | None]:
    """JR-M03: entering a done-class status without an explicit resolution
    defaults to ``done``; leaving the done class always clears it."""
    resolution_values: dict[str, str | None] = {}
    if next_category == "done":
        if not work_item.resolution:
            resolution_values["resolution"] = "done"
    elif work_item.resolution is not None:
        resolution_values["resolution"] = None
    return resolution_values


async def _apply_status_update(
    db: AsyncSession,
    work_item: WorkItem,
    *,
    conditions: list,
    next_status: str,
    resolution_values: dict[str, str | None],
) -> WorkItem | None:
    """Compare-and-set the status write and synchronize the loaded instance."""
    result = await db.execute(
        update(WorkItem)
        .where(*conditions)
        .values(status=next_status, revision=WorkItem.revision + 1, **resolution_values)
        .returning(WorkItem)
    )
    updated = result.scalar_one_or_none()
    if updated is None:
        return None
    # Synchronize the identity-mapped instance: the Core UPDATE does not
    # refresh other cached copies, and a same-session caller (MCP tools,
    # batch flows) would otherwise validate the next transition against a
    # stale status.
    work_item.status = updated.status
    work_item.revision = updated.revision
    work_item.resolution = updated.resolution
    return updated


async def _record_direct_status_change(
    db: AsyncSession,
    user: User,
    work_item: WorkItem,
    *,
    work_item_id: uuid.UUID,
    before_status: str,
    before_revision: int,
    next_status: str,
    entrypoint: str,
    actor_type: str | None,
) -> None:
    """Audit a direct transition and fan out its watcher and stream events."""
    await AuditService.log_work_item_mutation(
        db,
        user_id=user.id,
        action="work_item.status_change",
        entity_id=str(work_item_id),
        entrypoint=entrypoint,
        from_status=before_status,
        to_status=next_status,
        before_revision=before_revision,
        after_revision=work_item.revision,
        actor_type=actor_type or user.actor_type,
    )
    # JR-U08: watchers hear about the direct transition; the combined
    # field+status path in commands.update_work_item dispatches its
    # own merged notification instead.
    from app.notifications.work_item_events import notify_watchers_of_changes

    await notify_watchers_of_changes(
        db,
        work_item=work_item,
        actor=user,
        event_type="work_item.status_changed",
        changes=[f"状态 {before_status} → {next_status}"],
        email_prefix="事项更新",
    )
    # JR-U10: durable project-stream event (only on direct entry
    # points; the combined field+status path emits its own event).
    from app.events.project_stream import append_project_event

    await append_project_event(
        db,
        project_id=work_item.project_id,
        user_id=user.id,
        action="work_item.status_change",
        entity_type="work_item",
        entity_id=work_item.id,
        entity_title=work_item.title,
    )


def _duplicate_id_failures(
    work_item_ids: list[uuid.UUID], unique_ids: list[uuid.UUID]
) -> list[StatusTransitionFailure]:
    """Fail duplicate targets: repeating an item in one batch is ambiguous."""
    if len(unique_ids) == len(work_item_ids):
        return []
    seen: set[uuid.UUID] = set()
    duplicate_ids: list[uuid.UUID] = []
    for item_id in work_item_ids:
        if item_id in seen and item_id not in duplicate_ids:
            duplicate_ids.append(item_id)
        seen.add(item_id)
    return [
        StatusTransitionFailure(
            work_item_id=item_id,
            code="invalid_transition",
            reason="同一事项不能在批量请求中重复出现",
        )
        for item_id in dict.fromkeys(duplicate_ids)
    ]


def _unexpected_revision_failures(
    expected_revisions: dict[uuid.UUID, int] | None, unique_ids: list[uuid.UUID]
) -> list[StatusTransitionFailure]:
    """Fail revision conditions pointing at items outside this batch."""
    if not expected_revisions:
        return []
    unexpected_ids = set(expected_revisions).difference(unique_ids)
    return [
        StatusTransitionFailure(
            work_item_id=item_id,
            code="invalid_transition",
            reason="版本号不属于本次批量请求",
        )
        for item_id in sorted(unexpected_ids, key=str)
    ]


def _transition_rule_failures(
    existing_rows: list[WorkItem],
    next_status: str,
    expected_revisions: dict[uuid.UUID, int] | None,
    allowed_custom: set[tuple[uuid.UUID | None, uuid.UUID | None, str]],
) -> list[StatusTransitionFailure]:
    """Validate per-item revision expectations and workflow rules."""
    failures: list[StatusTransitionFailure] = []
    for work_item in existing_rows:
        expected_revision = (expected_revisions or {}).get(work_item.id)
        if expected_revision is not None and work_item.revision != expected_revision:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=work_item.id,
                    code="revision_conflict",
                    reason="事项已被其他人更新，请刷新后重试",
                )
            )
            continue
        if not _is_allowed_transition(work_item, next_status, allowed_custom):
            failures.append(
                StatusTransitionFailure(
                    work_item_id=work_item.id,
                    code="invalid_transition",
                    reason=f"不允许从 {work_item.status} 流转到 {next_status}",
                )
            )
    return failures


def _per_item_conditions(
    unique_ids: list[uuid.UUID], expected_revisions: dict[uuid.UUID, int] | None
) -> list:
    """One guarded UPDATE condition per target, merged with OR."""
    per_item_conditions = []
    for item_id in unique_ids:
        item_conditions = [WorkItem.id == item_id]
        expected_revision = (expected_revisions or {}).get(item_id)
        if expected_revision is not None:
            item_conditions.append(WorkItem.revision == expected_revision)
        per_item_conditions.append(and_(*item_conditions))
    return per_item_conditions


def _concurrent_update_failures(
    unique_ids: list[uuid.UUID],
    updated_by_id: dict[uuid.UUID, WorkItem],
    expected_revisions: dict[uuid.UUID, int] | None,
) -> list[StatusTransitionFailure]:
    """Classify rows lost between preflight and the guarded write."""
    return [
        StatusTransitionFailure(
            work_item_id=item_id,
            code=(
                "revision_conflict"
                if (expected_revisions or {}).get(item_id) is not None
                else "not_found"
            ),
            reason=(
                "事项已被其他人更新，请刷新后重试"
                if (expected_revisions or {}).get(item_id) is not None
                else "事项不存在"
            ),
        )
        for item_id in unique_ids
        if item_id not in updated_by_id
    ]


async def change_work_items_status(
    db: AsyncSession,
    user: User,
    work_item_ids: list[uuid.UUID],
    next_status: str,
    *,
    expected_revisions: dict[uuid.UUID, int] | None = None,
    entrypoint: str = "http",
    audit: bool = True,
) -> list[WorkItem]:
    """Atomically change a set of statuses after a bounded preflight.

    All reads happen before the single write statement.  The write includes
    every supplied revision condition, so a concurrent update can only result
    in a rejected batch; it can never leave a partial status update behind.
    The batch is one logical modification and records exactly one summary
    audit entry on success — none when the batch is rejected.
    """

    unique_ids = list(dict.fromkeys(work_item_ids))
    failures: list[StatusTransitionFailure] = _duplicate_id_failures(work_item_ids, unique_ids)
    failures.extend(_unexpected_revision_failures(expected_revisions, unique_ids))

    if not unique_ids:
        failures.append(
            StatusTransitionFailure(
                work_item_id=uuid.UUID(int=0),
                code="invalid_transition",
                reason="批量请求至少需要一个事项",
            )
        )
        raise BatchStatusTransitionRejected(failures)

    rows = (
        await db.execute(select(WorkItem).where(WorkItem.id.in_(unique_ids)))
    ).scalars().all()
    by_id = {work_item.id: work_item for work_item in rows}
    before_revisions = {work_item.id: work_item.revision for work_item in rows}

    # Authorize every row before returning any validation detail.  This keeps
    # a mixed request from becoming an existence oracle for another project.
    await ensure_work_item_status_permissions(db, user, rows)

    failures.extend(
        StatusTransitionFailure(
            work_item_id=item_id,
            code="not_found",
            reason="事项不存在",
        )
        for item_id in unique_ids
        if item_id not in by_id
    )

    existing_rows = [by_id[item_id] for item_id in unique_ids if item_id in by_id]
    category_by_item: dict[uuid.UUID, str] = {}
    project_ids = {
        work_item.project_id
        for work_item in existing_rows
        if work_item.project_id is not None
    }
    status_rows = (
        await db.execute(
            select(
                WorkflowStatus.project_id,
                WorkflowStatus.is_active,
                WorkflowStatus.category,
            ).where(
                WorkflowStatus.project_id.in_(project_ids),
                WorkflowStatus.key == next_status,
            )
        )
    ).all() if project_ids and next_status not in STATUS_CATEGORIES else []
    status_by_project = {
        project_id: (is_active, category)
        for project_id, is_active, category in status_rows
    }
    for work_item in existing_rows:
        status_info = status_by_project.get(work_item.project_id)
        if status_info is not None and not status_info[0]:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=work_item.id,
                    code="invalid_transition",
                    reason=f"状态 {next_status} 已停用",
                )
            )
            continue
        category = status_info[1] if status_info is not None else STATUS_CATEGORIES.get(next_status)
        if category is None:
            failures.append(
                StatusTransitionFailure(
                    work_item_id=work_item.id,
                    code="invalid_transition",
                    reason=f"项目中不存在有效状态 {next_status}",
                )
            )
            continue
        category_by_item[work_item.id] = category
    allowed_custom = await _load_custom_transition_keys(db, existing_rows, next_status)
    failures.extend(
        _transition_rule_failures(existing_rows, next_status, expected_revisions, allowed_custom)
    )

    if category_by_item and any(
        category_by_item.get(item.id) in {"in_progress", "done"}
        for item in existing_rows
    ):
        blocked_ids = await _items_with_open_blockers(db, existing_rows)
        failures.extend(
            StatusTransitionFailure(
                work_item_id=item.id,
                code="invalid_transition",
                reason="存在未完成的前置事项",
            )
            for item in existing_rows
            if item.id in blocked_ids
            and category_by_item.get(item.id) in {"in_progress", "done"}
        )

    if failures:
        raise BatchStatusTransitionRejected(failures)

    done_without_resolution = [
        item.id
        for item in existing_rows
        if category_by_item.get(item.id) == "done" and not item.resolution
    ]
    leaving_done = [
        item.id
        for item in existing_rows
        if category_by_item.get(item.id) != "done" and item.resolution is not None
    ]
    resolution_update = case(
        (WorkItem.id.in_(done_without_resolution), "done"),
        (WorkItem.id.in_(leaving_done), None),
        else_=WorkItem.resolution,
    )
    result = await db.execute(
        update(WorkItem)
        .where(or_(*_per_item_conditions(unique_ids, expected_revisions)))
        .values(
            status=next_status,
            revision=WorkItem.revision + 1,
            resolution=resolution_update,
        )
        .returning(WorkItem)
    )
    updated_by_id = {work_item.id: work_item for work_item in result.scalars().all()}
    if len(updated_by_id) != len(unique_ids):
        # The preflight and write are in the same transaction, but another
        # writer may still win between them.  Roll back this statement before
        # exposing a conflict so test overrides and production sessions agree.
        await db.rollback()
        raise BatchStatusTransitionRejected(
            _concurrent_update_failures(unique_ids, updated_by_id, expected_revisions)
        )

    if audit:
        await AuditService.log_work_item_mutation(
            db,
            user_id=user.id,
            action="work_item.bulk_status_change",
            entity_id=str(uuid.uuid4()),
            entrypoint=entrypoint,
            to_status=next_status,
            extra={
                "item_count": len(updated_by_id),
                "item_ids": [str(item_id) for item_id in unique_ids],
                "before_revisions": {
                    str(item_id): before_revisions[item_id]
                    for item_id in updated_by_id
                },
                "from_statuses": sorted(
                    {by_id[item_id].status for item_id in updated_by_id if item_id in by_id}
                ),
            },
            actor_type=user.actor_type,
        )

    return [updated_by_id[item_id] for item_id in unique_ids]


async def ensure_work_item_status_permission(
    db: AsyncSession, user: User, work_item: WorkItem
) -> None:
    """Check the edit permission needed by a single status transition."""

    if work_item.project_id:
        await ensure_project_permission(
            db,
            user,
            work_item.project_id,
            PermissionResource.work_items,
            PermissionAction.edit,
        )
    elif user.role != UserRole.admin.value and work_item.reporter_id != user.id:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="无权访问该事项",
        )


async def _items_with_open_blockers(
    db: AsyncSession, items: Sequence[WorkItem]
) -> set[uuid.UUID]:
    """Return dependent item IDs whose project enforces an unfinished blocker.

    ``blocks`` is the canonical persisted direction. Legacy ``blocked_by``
    links are interpreted in reverse so older rows retain their meaning.
    Only status category ``done`` resolves a blocker, including custom states.
    """
    requested = await _dependency_enabled_items(db, items)
    if not requested:
        return set()
    blocker_to_dependents = await _load_blocker_links(db, requested)
    if not blocker_to_dependents:
        return set()
    return await _unfinished_blocker_dependents(db, requested, blocker_to_dependents)


async def _dependency_enabled_items(
    db: AsyncSession, items: Sequence[WorkItem]
) -> dict[uuid.UUID, WorkItem]:
    """Keep only project items whose project enforces blocker checks."""
    requested = {item.id: item for item in items if item.project_id is not None}
    if not requested:
        return {}
    project_ids = {item.project_id for item in requested.values()}
    enabled_projects = set(
        (
            await db.scalars(
                select(Project.id).where(
                    Project.id.in_(project_ids),
                    Project.block_on_dependencies.is_(True),
                )
            )
        ).all()
    )
    return {
        item_id: item
        for item_id, item in requested.items()
        if item.project_id in enabled_projects
    }


async def _load_blocker_links(
    db: AsyncSession, requested: dict[uuid.UUID, WorkItem]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Map each blocker id to the requested dependents it blocks."""
    links = (
        await db.execute(
            select(WorkItemLink).where(
                (
                    (WorkItemLink.link_type == "blocks")
                    & (WorkItemLink.target_id.in_(requested))
                )
                | (
                    (WorkItemLink.link_type == "blocked_by")
                    & (WorkItemLink.source_id.in_(requested))
                )
            )
        )
    ).scalars().all()
    blocker_to_dependents: dict[uuid.UUID, set[uuid.UUID]] = {}
    for link in links:
        if link.link_type == "blocks":
            blocker_id, dependent_id = link.source_id, link.target_id
        else:
            dependent_id, blocker_id = link.source_id, link.target_id
        if requested.get(dependent_id) is None:
            continue
        blocker_to_dependents.setdefault(blocker_id, set()).add(dependent_id)
    return blocker_to_dependents


async def _unfinished_blocker_dependents(
    db: AsyncSession,
    requested: dict[uuid.UUID, WorkItem],
    blocker_to_dependents: dict[uuid.UUID, set[uuid.UUID]],
) -> set[uuid.UUID]:
    """Dependents of same-project blockers that are not in a done category."""
    blockers = (
        await db.execute(
            select(WorkItem).where(WorkItem.id.in_(blocker_to_dependents))
        )
    ).scalars().all()
    blocked: set[uuid.UUID] = set()
    category_cache: dict[tuple[uuid.UUID | None, str], str | None] = {}
    for blocker in blockers:
        same_project_dependents = {
            dependent_id
            for dependent_id in blocker_to_dependents.get(blocker.id, ())
            if requested[dependent_id].project_id == blocker.project_id
        }
        if not same_project_dependents:
            continue
        cache_key = (blocker.project_id, blocker.status)
        if cache_key not in category_cache:
            try:
                category_cache[cache_key] = await status_category_for(
                    db, blocker.project_id, blocker.status
                )
            except HTTPException:
                category_cache[cache_key] = None
        if category_cache[cache_key] != "done":
            blocked.update(same_project_dependents)
    return blocked


async def _load_project_roles(
    db: AsyncSession, user: User, project_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str | None]:
    """Resolve each membership role with a fixed number of queries."""
    project_rows = await db.execute(
        select(Project.id, Project.owner_id).where(Project.id.in_(project_ids))
    )
    owners = {project_id: owner_id for project_id, owner_id in project_rows.all()}
    member_rows = await db.execute(
        select(ProjectMember.project_id, ProjectMember.role).where(
            ProjectMember.project_id.in_(project_ids),
            ProjectMember.user_id == user.id,
        )
    )
    members = {project_id: role for project_id, role in member_rows.all()}
    return {
        project_id: (
            MemberRole.owner.value
            if owners.get(project_id) == user.id
            else members.get(project_id)
        )
        for project_id in project_ids
    }


async def _load_role_permissions(
    db: AsyncSession, project_ids: set[uuid.UUID], roles: dict[uuid.UUID, str | None]
) -> dict[tuple[uuid.UUID, str], bool]:
    """Fetch configured edit permissions for non-owner roles in one query."""
    non_owner_roles = {
        (project_id, role)
        for project_id, role in roles.items()
        if role is not None and role != MemberRole.owner.value
    }
    if not non_owner_roles:
        return {}
    permission_rows = await db.execute(
        select(
            RolePermission.project_id,
            RolePermission.role,
            RolePermission.allowed,
        ).where(
            RolePermission.project_id.in_(project_ids),
            RolePermission.role.in_({role for _, role in non_owner_roles}),
            RolePermission.resource == PermissionResource.work_items.value,
            RolePermission.action == PermissionAction.edit.value,
        )
    )
    return {
        (project_id, role): allowed
        for project_id, role, allowed in permission_rows.all()
    }


def _role_may_edit(
    permissions: dict[tuple[uuid.UUID, str], bool], project_id: uuid.UUID, role: str
) -> bool:
    """Resolve a role's edit permission, falling back to defaults."""
    allowed = permissions.get((project_id, role))
    if allowed is None:
        allowed = _default_allowed(
            role, PermissionResource.work_items.value, PermissionAction.edit.value
        )
    return allowed


async def _ensure_roles_may_edit(
    db: AsyncSession, project_ids: set[uuid.UUID], roles: dict[uuid.UUID, str | None]
) -> None:
    """Require work-item edit permission for every resolved non-owner role."""
    permissions = await _load_role_permissions(db, project_ids, roles)
    for project_id, role in roles.items():
        if role is None or role == MemberRole.owner.value:
            continue
        if not _role_may_edit(permissions, project_id, role):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail="当前角色没有执行该操作的权限",
            )


async def ensure_work_item_status_permissions(
    db: AsyncSession, user: User, work_items: Sequence[WorkItem]
) -> None:
    """Authorize a batch with a fixed number of project-scope queries."""

    if user.role == UserRole.admin.value:
        return

    project_ids = {item.project_id for item in work_items if item.project_id is not None}
    if project_ids:
        roles = await _load_project_roles(db, user, project_ids)
        if any(role is None for role in roles.values()):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail="当前用户不是项目成员",
            )
        await _ensure_roles_may_edit(db, project_ids, roles)

    if any(
        item.project_id is None and item.reporter_id != user.id
        for item in work_items
    ):
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="无权访问该事项",
        )


async def _load_custom_transition_keys(
    db: AsyncSession,
    work_items: list[WorkItem],
    next_status: str,
) -> set[tuple[uuid.UUID | None, uuid.UUID | None, str]]:
    """Load all relevant project/team rules in one query for a batch."""

    project_ids = {item.project_id for item in work_items if item.project_id is not None}
    team_ids = {item.team_id for item in work_items if item.team_id is not None}
    current_statuses = {item.status for item in work_items}
    if not project_ids and not team_ids:
        return set()

    scope_filters = []
    if project_ids:
        scope_filters.append(WorkflowTransition.project_id.in_(project_ids))
    if team_ids:
        scope_filters.append(WorkflowTransition.team_id.in_(team_ids))
    result = await db.execute(
        select(WorkflowTransition).where(
            WorkflowTransition.entity_type == WorkflowEntityType.work_item.value,
            WorkflowTransition.from_status.in_(current_statuses),
            WorkflowTransition.to_status == next_status,
            WorkflowTransition.is_active.is_(True),
            or_(*scope_filters),
        )
    )
    return {
        (transition.project_id, transition.team_id, transition.from_status)
        for transition in result.scalars().all()
    }


def _is_allowed_transition(
    work_item: WorkItem,
    next_status: str,
    custom_keys: set[tuple[uuid.UUID | None, uuid.UUID | None, str]],
) -> bool:
    if work_item.status == next_status:
        return True
    if work_item.team_id is not None and (
        work_item.project_id,
        work_item.team_id,
        work_item.status,
    ) in custom_keys:
        return True
    if work_item.project_id is not None and (
        work_item.project_id,
        None,
        work_item.status,
    ) in custom_keys:
        return True
    return next_status in ALLOWED_TRANSITIONS.get(work_item.status, set())
