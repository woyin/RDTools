"""Centralized SprintItem assignment/adoption rules (D12).

One module answers every "may this item be scheduled into this sprint with
this executor" question, so the manual assignment endpoint and the AI
suggestion adoption flow cannot drift. Adoption is atomic: the reviewed
suggestion version is checked against current candidate revisions and every
assignment is validated BEFORE any SprintItem row is written; the adoption
receipt and the decision-ledger entry commit with the items.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_schedule import AIScheduleSuggestion
from app.models.ai_schedule_adoption import AIScheduleAdoption
from app.core.permissions import ensure_project_permission
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.team import ProjectMember
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
from app.sprints.schemas import (
    ScheduleSuggestionApplyRequest,
    ScheduleSuggestionAssignmentApply,
)
from app.work_items.access import WorkItemPrincipal


async def ensure_sprint_in_project(
    db: AsyncSession, sprint_id: uuid.UUID, project_id: uuid.UUID
) -> Sprint:
    sprint = await db.get(Sprint, sprint_id)
    if sprint is None or sprint.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="迭代不存在或不属于该项目",
        )
    return sprint


async def ensure_work_item_schedulable(
    db: AsyncSession,
    *,
    work_item_id: uuid.UUID,
    project_id: uuid.UUID,
    expected_revision: int | None,
) -> WorkItem:
    """The target item must exist in-project and match the reviewed version."""
    item = await db.get(WorkItem, work_item_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="事项不存在或不属于该项目",
        )
    if expected_revision is not None and item.revision != expected_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="事项已被其他人更新，建议基于旧版本，请重新生成或复核",
        )
    return item


async def ensure_executor_eligible(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    assignee_id: uuid.UUID | None,
) -> None:
    """Executors may be humans or agent-kind project members.

    A project owner qualifies without a membership row; everyone else needs
    one. Agents must be agent-kind users and project members (same rule as
    the manual endpoint).
    """
    if assignee_id is None:
        return
    user = await db.get(User, assignee_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="执行者不存在或已停用",
        )
    if user.user_kind == UserKind.agent.value:
        member = await db.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == assignee_id,
            )
        )
        if member.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Agent 指派对象必须是项目成员",
            )
        return
    # Human: owner or member.
    project = await db.get(Project, project_id)
    if project is not None and project.owner_id == assignee_id:
        return
    member = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == assignee_id,
        )
    )
    if member.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="执行者必须是该项目成员",
        )


async def ensure_no_duplicate_sprint_item(
    db: AsyncSession,
    *,
    sprint_id: uuid.UUID,
    work_item_id: uuid.UUID,
) -> None:
    """One work item appears in a sprint at most once (per adoption and per
    manual assignment)."""
    existing = await db.execute(
        select(SprintItem).where(
            SprintItem.sprint_id == sprint_id,
            SprintItem.work_item_id == work_item_id,
        )
    )
    if existing.scalars().first() is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="该事项已在迭代中",
        )


async def create_sprint_item_governed(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    sprint: Sprint,
    work_item: WorkItem,
    assignee_id: uuid.UUID | None = None,
) -> SprintItem:
    """Create one SprintItem under the centralized rules (manual + AI path).

    JR-M09: membership requires a linked work item; a work item may sit in
    at most one planning/active sprint at a time (409 on violation).
    """
    await ensure_executor_eligible(
        db, project_id=sprint.project_id, assignee_id=assignee_id
    )
    await ensure_no_duplicate_sprint_item(
        db, sprint_id=sprint.id, work_item_id=work_item.id
    )
    if sprint.status in (SprintStatus.planning, SprintStatus.active):
        conflicting = await db.execute(
            select(SprintItem.id)
            .join(Sprint, Sprint.id == SprintItem.sprint_id)
            .where(
                SprintItem.work_item_id == work_item.id,
                Sprint.id != sprint.id,
                Sprint.status.in_((SprintStatus.planning, SprintStatus.active)),
            )
        )
        if conflicting.first() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该事项已在进行中的迭代中",
            )
    item = SprintItem(
        sprint_id=sprint.id,
        work_item_id=work_item.id,
        assignee_id=assignee_id,
    )
    db.add(item)
    await db.flush()
    return item


def _validated_apply_request(request: dict[str, Any]) -> ScheduleSuggestionApplyRequest:
    """Parse the apply body; an empty selection keeps its own message."""
    assignments = request.get("assignments")
    if not isinstance(assignments, list) or not assignments:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="请至少选择一条建议进行应用",
        )
    for entry in assignments:
        # JR-M09: membership-only sprint items — every assignment must
        # reference an existing work item.
        if not isinstance(entry, dict) or not entry.get("item_id"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="建议中的每个分配都必须关联既有工作事项",
            )
    try:
        return ScheduleSuggestionApplyRequest.model_validate(
            {
                "operation_id": request.get("operation_id"),
                "assignments": assignments,
            }
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="应用请求必须包含 1 到 100 个条目，且操作 ID 为 1 到 100 个字符",
        ) from exc


def _apply_request_hash(
    suggestion_id: uuid.UUID,
    sprint_id: uuid.UUID,
    parsed: ScheduleSuggestionApplyRequest,
) -> str:
    """Normalized request digest: assignments sorted by item id."""
    payload = {
        "suggestion_id": str(suggestion_id),
        "sprint_id": str(sprint_id),
        "assignments": [
            {
                "item_id": str(entry.item_id),
                "assignee_id": str(entry.assignee_id) if entry.assignee_id else None,
                "replace_existing": entry.replace_existing,
            }
            for entry in sorted(parsed.assignments, key=lambda entry: str(entry.item_id))
        ],
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


async def _replay_schedule_adoption(
    db: AsyncSession,
    suggestion_id: uuid.UUID,
    operation_id: str,
    request_hash: str,
) -> dict[str, Any] | None:
    """Answer a repeated operation id from the durable receipt."""
    receipt = await db.scalar(
        select(AIScheduleAdoption).where(
            AIScheduleAdoption.suggestion_id == suggestion_id,
            AIScheduleAdoption.operation_id == operation_id,
        )
    )
    if receipt is None:
        return None
    if receipt.request_hash != request_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="操作 ID 已被其他请求使用，且请求内容不一致",
        )
    return {
        "replayed": True,
        "receipt_id": receipt.id,
        "created": await _receipt_item_entries(
            db, receipt.created_ids or [], with_assignee=False
        ),
        "updated": await _receipt_item_entries(
            db, receipt.updated_ids or [], with_assignee=True
        ),
    }


async def _receipt_item_entries(
    db: AsyncSession, item_ids: list[str], *, with_assignee: bool
) -> list[dict[str, Any]]:
    """Rebuild a replay's item references from the rows the receipt names."""
    if not item_ids:
        return []
    rows = (
        await db.execute(
            select(SprintItem).where(SprintItem.id.in_([uuid.UUID(str(i)) for i in item_ids]))
        )
    ).scalars().all()
    by_id = {str(row.id): row for row in rows}
    entries: list[dict[str, Any]] = []
    for item_id in item_ids:
        row = by_id.get(str(item_id))
        if row is None:
            entries.append({"id": str(item_id), "kind": "sprint_item"})
            continue
        entry: dict[str, Any] = {
            "id": str(item_id),
            "kind": "sprint_item",
            "item_id": str(row.work_item_id),
        }
        if with_assignee:
            entry["assignee_id"] = str(row.assignee_id) if row.assignee_id else None
        entries.append(entry)
    return entries


async def _sprint_items_by_work_item(
    db: AsyncSession, sprint_id: uuid.UUID
) -> dict[uuid.UUID, SprintItem]:
    rows = (
        await db.execute(select(SprintItem).where(SprintItem.sprint_id == sprint_id))
    ).scalars().all()
    return {row.work_item_id: row for row in rows}


async def _ensure_not_scheduled_elsewhere(
    db: AsyncSession, *, sprint: Sprint, work_item_id: uuid.UUID
) -> None:
    """A work item may sit in at most one planning/active sprint (409)."""
    if sprint.status not in (SprintStatus.planning, SprintStatus.active):
        return
    conflicting = await db.execute(
        select(SprintItem.id)
        .join(Sprint, Sprint.id == SprintItem.sprint_id)
        .where(
            SprintItem.work_item_id == work_item_id,
            Sprint.id != sprint.id,
            Sprint.status.in_((SprintStatus.planning, SprintStatus.active)),
        )
    )
    if conflicting.first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该事项已在进行中的迭代中",
        )


async def _apply_created_items(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    sprint: Sprint,
    creates: list[tuple[WorkItem, ScheduleSuggestionAssignmentApply]],
) -> list[dict[str, Any]]:
    created: list[dict[str, Any]] = []
    for work_item, entry in creates:
        item = await create_sprint_item_governed(
            db,
            principal,
            sprint=sprint,
            work_item=work_item,
            assignee_id=entry.assignee_id,
        )
        created.append(
            {"id": str(item.id), "kind": "sprint_item", "item_id": str(work_item.id)}
        )
    return created


async def _apply_updated_items(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    updates: list[tuple[SprintItem, ScheduleSuggestionAssignmentApply]],
) -> list[dict[str, Any]]:
    """Reassign existing rows; the reviewer of a row is never changed."""
    from app.audit_logs.service import AuditService

    updated: list[dict[str, Any]] = []
    for item, entry in updates:
        previous = item.assignee_id
        if previous != entry.assignee_id:
            item.assignee_id = entry.assignee_id
            await AuditService.log_action(
                db,
                user_id=principal.user.id,
                action="sprint_item.assignee_change",
                entity_type="sprint_item",
                entity_id=str(item.id),
                changes={
                    "from": str(previous) if previous else None,
                    "to": str(entry.assignee_id) if entry.assignee_id else None,
                },
                actor_type=principal.user.actor_type,
            )
        updated.append(
            {
                "id": str(item.id),
                "kind": "sprint_item",
                "item_id": str(item.work_item_id),
                "assignee_id": str(item.assignee_id) if item.assignee_id else None,
            }
        )
    await db.flush()
    return updated


async def apply_schedule_suggestion(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    suggestion_id: uuid.UUID,
    request: dict[str, Any],
) -> dict[str, Any]:
    """Atomically apply the reviewed assignments of one schedule suggestion.

    Every entry passes the full preflight — item revision, executor
    eligibility, duplicate placement, replace_existing — before the first row
    is written, so one invalid entry leaves the suggestion unapplied. The
    receipt lives in ai_schedule_adoptions: (suggestion_id, operation_id)
    answers a replay from durable state, and the ledger note reports what the
    apply created and updated.
    """
    suggestion = await db.get(AIScheduleSuggestion, suggestion_id)
    if suggestion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="建议不存在"
        )
    if principal.scopes.restricts_projects() and str(suggestion.project_id) not in (
        principal.scopes.projects
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="建议不存在")
    await ensure_project_permission(
        db, principal.user, suggestion.project_id,
        PermissionResource.sprints, PermissionAction.edit,
    )

    parsed = _validated_apply_request(request)
    # The path sprint always wins: a body sprint_id cannot move the apply.
    sprint_id = uuid.UUID(str(request["sprint_id"]))
    sprint = await ensure_sprint_in_project(db, sprint_id, suggestion.project_id)

    request_hash = _apply_request_hash(suggestion.id, sprint_id, parsed)
    replay = await _replay_schedule_adoption(
        db, suggestion.id, parsed.operation_id, request_hash
    )
    if replay is not None:
        return replay

    plan = suggestion.suggestion or {}
    candidate_versions = plan.get("candidate_versions", {})
    existing_items = await _sprint_items_by_work_item(db, sprint_id)

    # --- Full preflight: nothing is written until every entry passes. ---
    creates: list[tuple[WorkItem, ScheduleSuggestionAssignmentApply]] = []
    updates: list[tuple[SprintItem, ScheduleSuggestionAssignmentApply]] = []
    seen: set[uuid.UUID] = set()
    for entry in parsed.assignments:
        work_item = await ensure_work_item_schedulable(
            db,
            work_item_id=entry.item_id,
            project_id=suggestion.project_id,
            expected_revision=candidate_versions.get(str(entry.item_id)),
        )
        await ensure_executor_eligible(
            db, project_id=suggestion.project_id, assignee_id=entry.assignee_id
        )
        if work_item.id in seen:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="该事项已在迭代中",
            )
        seen.add(work_item.id)
        current = existing_items.get(work_item.id)
        if current is None:
            await _ensure_not_scheduled_elsewhere(
                db, sprint=sprint, work_item_id=work_item.id
            )
            creates.append((work_item, entry))
        elif entry.replace_existing:
            updates.append((current, entry))
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="该事项已在迭代中",
            )

    # --- Apply: all entries validated; write them atomically. ---
    from app.ai.decisions import record_decision

    created = await _apply_created_items(db, principal, sprint, creates)
    updated = await _apply_updated_items(db, principal, updates)

    receipt = AIScheduleAdoption(
        suggestion_id=suggestion.id,
        operation_id=parsed.operation_id,
        request_hash=request_hash,
        decided_by=principal.user.id,
        created_ids=[entry["id"] for entry in created],
        updated_ids=[entry["id"] for entry in updated],
    )
    db.add(receipt)
    await record_decision(
        db,
        subject_type="ai_schedule_suggestion",
        subject_id=suggestion.id,
        decision="accepted",
        user_id=principal.user.id,
        note=f"applied {len(created)} created, {len(updated)} updated",
        project_id=suggestion.project_id,
        generation_batch_id=suggestion.id,
        task_type="schedule",
        prompt_version="unknown",
        generated_at=suggestion.created_at,
    )
    suggestion.accepted = True
    await db.flush()
    return {
        "replayed": False,
        "receipt_id": receipt.id,
        "created": created,
        "updated": updated,
    }


async def ensure_reviewer_eligible(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    reviewer_id: uuid.UUID | None,
) -> None:
    """Reviewers must be active HUMAN members (or the project owner).

    Agents may execute sprint items but never review them; changing the
    reviewer is audited by the caller.
    """
    if reviewer_id is None:
        return
    user = await db.get(User, reviewer_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="评审人不存在或已停用",
        )
    if user.user_kind == UserKind.agent.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="评审人必须是人类成员",
        )
    project = await db.get(Project, project_id)
    if project is not None and project.owner_id == reviewer_id:
        return
    member = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == reviewer_id,
        )
    )
    if member.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="评审人必须是该项目成员",
        )
