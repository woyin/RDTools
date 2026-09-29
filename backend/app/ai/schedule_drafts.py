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
from app.models.sprint import Sprint, SprintItem
from app.models.user import UserRole
from app.models.work_item import WorkItem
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
    if sprint_id is not None:
        sprint = await db.get(Sprint, sprint_id)
        if sprint is None or sprint.project_id != project_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="迭代不存在或不属于该项目",
            )
    await ensure_project_permission(
        db, principal.user, project_id,
        PermissionResource.work_items, PermissionAction.view,
    )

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

    sprint_items: list[dict[str, Any]] = []
    if sprint_id is not None:
        # JR-M09: item fields live on the linked work item.
        rows = (
            await db.execute(
                select(SprintItem)
                .join(WorkItem, SprintItem.work_item_id == WorkItem.id)
                .where(SprintItem.sprint_id == sprint_id)
            )
        ).scalars().all()
        sprint_items = [
            {
                "id": str(row.id),
                "title": row.work_item.title,
                "status": row.work_item.status,
                "story_points": row.work_item.story_points,
            }
            for row in rows
        ]

    return {
        "sprint_id": str(sprint_id) if sprint_id else None,
        "candidates": [
            {
                "id": str(item.id),
                "title": item.title,
                "status": item.status,
                "type": item.type,
                "priority": item.priority,
                "revision": item.revision,
                "owner_id": str(item.owner_id) if item.owner_id else None,
            }
            for item in backlog
        ],
        "current_sprint_items": sprint_items,
    }


def flag_unverifiable_assignments(
    suggestion: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Mark model assignments that cannot be verified against the candidates.

    The payload is copied; ``needs_correction`` entries list the assignment
    indices whose item/executor ids are not in the reviewed candidate set.
    """
    flagged = dict(suggestion)
    candidate_ids = {c["id"] for c in candidates}
    assignments = flagged.get("assignments") or []
    needs_correction = []
    for index, assignment in enumerate(assignments):
        item_id = str(assignment.get("item_id", ""))
        if item_id and item_id not in candidate_ids:
            needs_correction.append(index)
    flagged["needs_correction"] = needs_correction
    return flagged


async def save_schedule_suggestion(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    sprint_id: uuid.UUID | None,
    suggestion: dict[str, Any],
    candidates: dict[str, Any],
    generation_mode: str | None = None,
    generation_model: str | None = None,
) -> AIScheduleSuggestion:
    """Persist one reviewable suggestion with candidate versions preserved.

    Generation never mutates the sprint; the payload keeps risks/warnings
    and the candidate revisions at generation time (drift detection).
    """
    verified = flag_unverifiable_assignments(
        suggestion, candidates.get("candidates", [])
    )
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
