"""Persisted, reviewable AI schedule suggestions (D11).

Bridges the existing ``AIScheduleSuggestion`` model to the D08 shared draft
adoption metadata: generation stores the target sprint, candidate item
versions, candidate executors, and the suggestion payload verbatim (risks
and warnings preserved). Generation never mutates the sprint. Model
assignments that cannot be verified against the candidate set are flagged
for human correction.

Permission filtering happens before candidate retrieval: backlog items the
caller cannot see never enter the model prompt.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.ai_schedule import AIScheduleSuggestion
from app.models.permission import PermissionAction, PermissionResource
from app.models.executor_capacity import ExecutorCapacity
from app.models.sprint import Sprint, SprintItem
from app.models.team import ProjectMember
from app.models.user import User, UserKind, UserRole
from app.models.work_item import WorkItem, WorkItemLink
from app.work_items.access import WorkItemPrincipal
from app.work_items.categories import statuses_in_category


def _visible_project_condition(principal: WorkItemPrincipal):
    user = principal.user
    conditions = []
    if user.role != UserRole.admin.value:
        from app.models.project import Project
        from app.models.team import ProjectMember

        member_of = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        owned = select(Project.id).where(Project.owner_id == user.id)
        conditions.append(
            WorkItem.project_id.in_(member_of) | WorkItem.project_id.in_(owned)
        )
    if principal.scopes.restricts_projects():
        conditions.append(WorkItem.project_id.in_(principal.scopes.projects))
    if not conditions:
        return None
    return conditions[0] if len(conditions) == 1 else _or(*conditions)


from sqlalchemy import or_ as _or


async def _require_sprint(
    db: AsyncSession,
    sprint_id: uuid.UUID | None,
    project_id: uuid.UUID,
) -> None:
    """A named sprint must exist inside the caller's project."""
    if sprint_id is None:
        return
    sprint = await db.get(Sprint, sprint_id)
    if sprint is None or sprint.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="迭代不存在或不属于该项目",
        )


async def _load_backlog(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    project_id: uuid.UUID,
) -> list[WorkItem]:
    """Load the visible, unfinished backlog in priority order."""
    conditions = [WorkItem.project_id == project_id]
    visibility = _visible_project_condition(principal)
    if visibility is not None:
        conditions.append(visibility)
    backlog = (
        await db.execute(
            select(WorkItem)
            .where(
                *conditions,
                WorkItem.status.notin_(sorted(statuses_in_category("done"))),
            )
            .order_by(WorkItem.priority.asc(), WorkItem.created_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return list(backlog)


async def _load_blocked_by(
    db: AsyncSession,
    candidate_ids: set[uuid.UUID],
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Map each candidate to the items that block it."""
    blocked_by: dict[uuid.UUID, list[uuid.UUID]] = {}
    if not candidate_ids:
        return blocked_by
    links = (await db.scalars(
        select(WorkItemLink).where(
            WorkItemLink.link_type.in_(("blocks", "blocked_by")),
            WorkItemLink.target_id.in_(candidate_ids)
            | WorkItemLink.source_id.in_(candidate_ids),
        )
    )).all()
    for link in links:
        blocker_id, blocked_id = (
            (link.source_id, link.target_id)
            if link.link_type == "blocks"
            else (link.target_id, link.source_id)
        )
        if blocked_id in candidate_ids:
            blocked_by.setdefault(blocked_id, []).append(blocker_id)
    return blocked_by


async def _load_blockers(
    db: AsyncSession,
    blocked_by: dict[uuid.UUID, list[uuid.UUID]],
    project_id: uuid.UUID,
) -> dict[uuid.UUID, WorkItem]:
    """Load the blocker rows that stay inside the project."""
    blocker_ids = {identifier for values in blocked_by.values() for identifier in values}
    if not blocker_ids:
        return {}
    return {
        item.id: item
        for item in (await db.scalars(
            select(WorkItem).where(
                WorkItem.id.in_(blocker_ids),
                WorkItem.project_id == project_id,
            )
        )).all()
    }


async def _load_executors(db: AsyncSession, project_id: uuid.UUID) -> list[User]:
    """Load the active human and agent members of the project."""
    member_ids = set((await db.scalars(
        select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)
    )).all())
    from app.models.project import Project
    project = await db.get(Project, project_id)
    if project is not None:
        member_ids.add(project.owner_id)
    if not member_ids:
        return []
    return list((await db.scalars(
        select(User)
        .where(
            User.id.in_(member_ids),
            User.is_active.is_(True),
            User.user_kind.in_((UserKind.human.value, UserKind.agent.value)),
        )
        .order_by(User.full_name, User.username, User.id)
    )).all())


async def _capacity_by_user(
    db: AsyncSession,
    project_id: uuid.UUID,
    sprint_id: uuid.UUID | None,
) -> dict[str, dict[str, Any]]:
    """Prefer the sprint-specific capacity row over the project default."""
    capacity_query = select(ExecutorCapacity).where(
        ExecutorCapacity.project_id == project_id,
    )
    if sprint_id is not None:
        capacity_query = capacity_query.where(_or(
            ExecutorCapacity.sprint_id == sprint_id,
            ExecutorCapacity.sprint_id.is_(None),
        ))
    else:
        capacity_query = capacity_query.where(ExecutorCapacity.sprint_id.is_(None))
    capacity_rows = list((await db.scalars(capacity_query)).all())
    capacity_by_user: dict[str, dict[str, Any]] = {}
    for row in capacity_rows:
        existing = capacity_by_user.get(str(row.user_id))
        if existing is None or row.sprint_id == sprint_id:
            capacity_by_user[str(row.user_id)] = {
                "available_hours_per_day": row.available_hours_per_day,
                "capacity_share": row.capacity_share,
                "unavailable_dates": row.unavailable_dates or [],
                "max_review_slots": row.max_review_slots,
                "revision": row.revision,
            }
    return capacity_by_user


async def _sprint_items(
    db: AsyncSession,
    sprint_id: uuid.UUID | None,
) -> list[dict[str, Any]]:
    """List the items already scheduled in the target sprint."""
    if sprint_id is None:
        return []
    # JR-M09: item fields live on the linked work item.
    rows = (
        await db.execute(
            select(SprintItem)
            .join(WorkItem, SprintItem.work_item_id == WorkItem.id)
            .where(SprintItem.sprint_id == sprint_id)
        )
    ).scalars().all()
    return [
        {
            "id": str(row.id),
            "title": row.work_item.title,
            "status": row.work_item.status,
            "story_points": row.work_item.story_points,
        }
        for row in rows
    ]


def _candidate_payload(
    item: WorkItem,
    blocked_by: dict[uuid.UUID, list[uuid.UUID]],
    blocker_items: dict[uuid.UUID, WorkItem],
) -> dict[str, Any]:
    """Describe one candidate together with its still-relevant blockers."""
    return {
        "id": str(item.id),
        "title": item.title,
        "status": item.status,
        "type": item.type,
        "priority": item.priority,
        "revision": item.revision,
        "owner_id": str(item.owner_id) if item.owner_id else None,
        "story_points": item.story_points,
        "blocked_by": [
            {
                "id": str(blocker_id),
                "title": blocker_items[blocker_id].title,
                "status": blocker_items[blocker_id].status,
                "story_points": blocker_items[blocker_id].story_points,
            }
            for blocker_id in blocked_by.get(item.id, [])
            if blocker_id in blocker_items
        ],
    }


def _executor_payload(
    user: User,
    capacity_by_user: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Describe one executor with the capacity row that applies to them."""
    return {
        "id": str(user.id),
        "name": user.full_name or user.username,
        "username": user.username,
        "kind": user.user_kind,
        "capacity": capacity_by_user.get(str(user.id)),
    }


async def collect_schedule_candidates(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    project_id: uuid.UUID,
    sprint_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Gather permission-filtered scheduling inputs: sprint + backlog items.

    Each candidate carries its current revision so the suggestion can be
    checked for drift at adoption time.
    """
    await _require_sprint(db, sprint_id, project_id)
    await ensure_project_permission(
        db, principal.user, project_id,
        PermissionResource.work_items, PermissionAction.view,
    )

    backlog = await _load_backlog(db, principal, project_id)
    candidate_ids = {item.id for item in backlog}
    blocked_by = await _load_blocked_by(db, candidate_ids)
    blocker_items = await _load_blockers(db, blocked_by, project_id)

    executors = await _load_executors(db, project_id)
    capacity_by_user = await _capacity_by_user(db, project_id, sprint_id)
    sprint_items = await _sprint_items(db, sprint_id)

    return {
        "sprint_id": str(sprint_id) if sprint_id else None,
        "candidates": [
            _candidate_payload(item, blocked_by, blocker_items) for item in backlog
        ],
        "current_sprint_items": sprint_items,
        "executors": [
            _executor_payload(user, capacity_by_user) for user in executors
        ],
    }


def flag_unverifiable_assignments(
    suggestion: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Mark model assignments that cannot be verified against the candidates.

    The payload is copied; ``needs_correction`` entries list the assignment
    indices whose item/executor ids are not in the reviewed candidate set.
    """
    return normalize_schedule_suggestion(
        suggestion, {"candidates": candidates, "executors": []}, None,
    )


def _executor_indexes(
    executors: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Index the candidate executors by id and by case-folded name."""
    executor_by_id = {str(row["id"]): row for row in executors}
    executor_by_name = {
        str(name).casefold(): row
        for row in executors
        for name in (row.get("name"), row.get("username"))
        if name
    }
    return executor_by_id, executor_by_name


def _has_assignee_hint(raw: dict[str, Any]) -> bool:
    """A row that names any assignee must be corrected, not silently emptied."""
    return bool(
        raw.get("assignee_id")
        or raw.get("assignee")
        or raw.get("executor")
        or raw.get("suggested_assignee")
    )


def _resolve_assignee(
    raw: dict[str, Any],
    executor_by_id: dict[str, dict[str, Any]],
    executor_by_name: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve a model-named executor only against the reviewed candidate set."""
    raw_assignee = raw.get("assignee_id")
    assignee = executor_by_id.get(str(raw_assignee)) if raw_assignee else None
    if assignee is None and not raw_assignee:
        name = raw.get("assignee") or raw.get("executor") or raw.get("suggested_assignee")
        assignee = executor_by_name.get(str(name).casefold()) if name else None
    return assignee


def _apply_assignee(
    normalized: dict[str, Any],
    raw: dict[str, Any],
    assignee: dict[str, Any] | None,
    warnings: list[str],
    title: Any,
) -> None:
    """Record the verified executor, or flag the row for human correction."""
    if assignee is None:
        normalized["assignee_id"] = None
        normalized["assignee_name"] = None
        normalized["assignee_kind"] = None
        if _has_assignee_hint(raw):
            warnings.append(f"{title} 的执行者建议不属于当前项目成员，需人工选择。")
        return
    normalized["assignee_id"] = str(assignee["id"])
    normalized["assignee_name"] = assignee.get("name") or assignee.get("username")
    normalized["assignee_kind"] = assignee.get("kind")


def _normalize_assignment(
    raw: Any,
    candidate_by_id: dict[str, dict[str, Any]],
    seen: set[str],
    executor_by_id: dict[str, dict[str, Any]],
    executor_by_name: dict[str, dict[str, Any]],
    warnings: list[str],
) -> dict[str, Any] | None:
    """Normalize one assignment; ``None`` means it needs human correction."""
    if not isinstance(raw, dict):
        return None
    item_id = str(raw.get("item_id") or raw.get("id") or "")
    candidate = candidate_by_id.get(item_id)
    if candidate is None or item_id in seen:
        return None
    seen.add(item_id)
    normalized = dict(raw)
    normalized.update({
        "item_id": item_id,
        "title": candidate.get("title", ""),
        "item_type": candidate.get("type", "task"),
        "story_points": candidate.get("story_points"),
    })
    assignee = _resolve_assignee(raw, executor_by_id, executor_by_name)
    _apply_assignee(
        normalized, raw, assignee, warnings, candidate.get("title", item_id),
    )
    return normalized


def _normalize_assignments(
    raw_assignments: list[Any],
    candidate_by_id: dict[str, dict[str, Any]],
    executor_by_id: dict[str, dict[str, Any]],
    executor_by_name: dict[str, dict[str, Any]],
    warnings: list[str],
) -> tuple[list[dict[str, Any]], list[int]]:
    """Normalize every suggested assignment and flag the unverifiable ones."""
    valid: list[dict[str, Any]] = []
    needs_correction: list[int] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_assignments):
        normalized = _normalize_assignment(
            raw, candidate_by_id, seen, executor_by_id, executor_by_name, warnings,
        )
        if normalized is None:
            needs_correction.append(index)
        else:
            valid.append(normalized)
    return valid, needs_correction


def _ready_item_ids(
    remaining: set[str],
    candidate_by_id: dict[str, dict[str, Any]],
) -> list[str]:
    """Items whose blockers are all scheduled outside the remaining set."""
    return [
        item_id for item_id in remaining
        if not any(
            blocker["id"] in remaining
            for blocker in candidate_by_id[item_id].get("blocked_by", [])
        )
    ]


def _order_by_blockers(
    valid: list[dict[str, Any]],
    candidate_by_id: dict[str, dict[str, Any]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    """Emit a blocker-respecting order, reporting cycles and reorderings."""
    by_id = {row["item_id"]: row for row in valid}
    remaining = set(by_id)
    ordered: list[dict[str, Any]] = []
    original_position = {row["item_id"]: index for index, row in enumerate(valid)}
    while remaining:
        ready = _ready_item_ids(remaining, candidate_by_id)
        if not ready:
            warnings.append("建议事项之间存在循环依赖，顺序需人工复核。")
            ordered.extend(
                by_id[item_id]
                for item_id in sorted(remaining, key=lambda item_id: original_position[item_id])
            )
            break
        ready.sort(key=lambda item_id: original_position[item_id])
        item_id = ready[0]
        ordered.append(by_id[item_id])
        remaining.remove(item_id)
    if [row["item_id"] for row in ordered] != [row["item_id"] for row in valid]:
        warnings.append("已按阻塞关系调整了建议顺序。")
    return ordered


def _append_blocker_warnings(
    ordered: list[dict[str, Any]],
    candidate_by_id: dict[str, dict[str, Any]],
    warnings: list[str],
) -> None:
    """Warn about planned items still blocked by unscheduled work."""
    selected_ids = {row["item_id"] for row in ordered}
    for row in ordered:
        for blocker in candidate_by_id[row["item_id"]].get("blocked_by", []):
            if blocker["status"] not in {"done", "closed"} and blocker["id"] not in selected_ids:
                warnings.append(f"{row['title']} 仍被未排入本建议的事项阻塞。")


def _append_capacity_warnings(
    ordered: list[dict[str, Any]],
    candidate_by_id: dict[str, dict[str, Any]],
    capacity_story_points: float | None,
    warnings: list[str],
) -> tuple[float, int]:
    """Compare planned points with capacity and return the totals used."""
    known_points = [
        float(candidate_by_id[row["item_id"]]["story_points"])
        for row in ordered
        if candidate_by_id[row["item_id"]].get("story_points") is not None
    ]
    unknown_points = sum(
        candidate_by_id[row["item_id"]].get("story_points") is None
        for row in ordered
    )
    planned_points = sum(known_points)
    if capacity_story_points is None:
        warnings.append("迭代故事点容量未知，无法核对建议总点数。")
    elif planned_points > capacity_story_points:
        warnings.append(
            f"建议共 {planned_points:g} 点，超过迭代容量 {capacity_story_points:g} 点。"
        )
    if unknown_points:
        warnings.append(f"{unknown_points} 个建议事项未估故事点，未计入容量比较。")
    return planned_points, unknown_points


def normalize_schedule_suggestion(
    suggestion: dict[str, Any],
    candidate_data: dict[str, Any],
    capacity_story_points: float | None,
) -> dict[str, Any]:
    """Keep only known items and executors, then validate order and capacity."""
    flagged = dict(suggestion)
    candidates = candidate_data.get("candidates", [])
    candidate_by_id = {str(row["id"]): row for row in candidates}
    executors = candidate_data.get("executors", [])
    executor_by_id, executor_by_name = _executor_indexes(executors)
    raw_assignments = flagged.get("assignments") or flagged.get("items") or []
    if not isinstance(raw_assignments, list):
        raw_assignments = []
    warnings = list(flagged.get("warnings") or [])
    valid, needs_correction = _normalize_assignments(
        raw_assignments, candidate_by_id, executor_by_id, executor_by_name, warnings,
    )

    ordered = _order_by_blockers(valid, candidate_by_id, warnings)
    _append_blocker_warnings(ordered, candidate_by_id, warnings)
    planned_points, unknown_points = _append_capacity_warnings(
        ordered, candidate_by_id, capacity_story_points, warnings,
    )

    flagged["assignments"] = ordered
    flagged.pop("items", None)
    flagged["needs_correction"] = needs_correction
    flagged["warnings"] = list(dict.fromkeys(str(value) for value in warnings if value))
    flagged["planning_validation"] = {
        "capacity_story_points": capacity_story_points,
        "planned_story_points": planned_points,
        "unknown_story_points_count": unknown_points,
    }
    return flagged


async def save_schedule_suggestion(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    sprint_id: uuid.UUID | None,
    suggestion: dict[str, Any],
    candidates: dict[str, Any],
    capacity_story_points: float | None = None,
    generation_mode: str | None = None,
    generation_model: str | None = None,
) -> AIScheduleSuggestion:
    """Persist one reviewable suggestion with candidate versions preserved.

    Generation never mutates the sprint; the payload keeps risks/warnings
    and the candidate revisions at generation time (drift detection).
    """
    verified = normalize_schedule_suggestion(suggestion, candidates, capacity_story_points)
    row = AIScheduleSuggestion(
        project_id=project_id,
        sprint_id=sprint_id,
        suggested_by=principal.user.id,
        suggestion={
            "plan": verified,
            "candidate_versions": {
                c["id"]: c["revision"] for c in candidates.get("candidates", [])
            },
            "current_sprint_items": candidates.get("current_sprint_items", []),
            "generation": {
                "mode": generation_mode,
                "model": generation_model,
            },
        },
    )
    db.add(row)
    await db.flush()
    return row


async def get_schedule_suggestion(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    suggestion_id: uuid.UUID,
) -> AIScheduleSuggestion:
    row = await db.get(AIScheduleSuggestion, suggestion_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="建议不存在")
    if principal.scopes.restricts_projects() and str(row.project_id) not in (
        principal.scopes.projects
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="建议不存在")
    await ensure_project_permission(
        db, principal.user, row.project_id,
        PermissionResource.work_items, PermissionAction.view,
    )
    return row
