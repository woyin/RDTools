"""Centralized SprintItem assignment/adoption rules (D12).

One module answers every "may this item be scheduled into this sprint with
this executor" question, so the manual assignment endpoint and the AI
suggestion adoption flow cannot drift. Adoption is atomic: the reviewed
suggestion version is checked against current candidate revisions and every
assignment is validated BEFORE any SprintItem row is written; the adoption
receipt and the decision-ledger entry commit with the items.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_schedule import AIScheduleSuggestion
from app.core.permissions import ensure_project_permission
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.team import ProjectMember
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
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


async def apply_schedule_suggestion(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    suggestion_id: uuid.UUID,
    request: dict[str, Any],
) -> dict[str, Any]:
    """Atomically apply a reviewed schedule suggestion (D12).

    Validates the full reviewed plan — item versions, executor eligibility,
    duplicates — BEFORE writing any SprintItem; one invalid entry aborts the
    whole suggestion. Adoption receipt + decision-ledger entry commit with
    the items. Repeated adoption never duplicates SprintItem rows.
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

    operation_id = request.get("operation_id")
    assignments = request.get("assignments")
    if not isinstance(assignments, list) or not assignments:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="建议中没有任何可应用的分配",
        )

    plan = suggestion.suggestion or {}
    candidate_versions = plan.get("candidate_versions", {})

    # --- Full preflight: nothing is written until every entry passes. ---
    sprint_id = uuid.UUID(request["sprint_id"])
    sprint = await ensure_sprint_in_project(db, sprint_id, suggestion.project_id)

    resolved: list[tuple[WorkItem, dict[str, Any]]] = []
    for entry in assignments:
        item_id = entry.get("item_id")
        if not item_id:
            # JR-M09: membership-only sprint items — every assignment must
            # reference an existing work item.
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="建议中的每个分配都必须关联既有工作事项",
            )
        version = candidate_versions.get(item_id)
        work_item = await ensure_work_item_schedulable(
            db,
            work_item_id=uuid.UUID(item_id),
            project_id=suggestion.project_id,
            expected_revision=version,
        )
        await ensure_no_duplicate_sprint_item(
            db, sprint_id=sprint_id, work_item_id=work_item.id
        )
        assignee_raw = entry.get("assignee_id")
        assignee_id = uuid.UUID(assignee_raw) if assignee_raw else None
        await ensure_executor_eligible(
            db, project_id=suggestion.project_id, assignee_id=assignee_id
        )
        resolved.append((work_item, entry))

    # --- Apply: all entries validated; write them atomically. ---
    from app.ai.decisions import record_decision
    from app.models.draft_adoption import DraftAdoption

    created: list[dict[str, Any]] = []
    for work_item, entry in resolved:
        item = await create_sprint_item_governed(
            db,
            principal,
            sprint=sprint,
            work_item=work_item,
            assignee_id=(
                uuid.UUID(entry["assignee_id"]) if entry.get("assignee_id") else None
            ),
        )
        created.append({"id": str(item.id), "kind": "sprint_item"})

    import hashlib

    request_hash = hashlib.sha256(
        json.dumps(request, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    receipt = DraftAdoption(
        draft_id=suggestion.id,
        operation_id=operation_id,
        request_hash=request_hash,
        decision=True,
        decided_by=principal.user.id,
        created_case_ids=[c["id"] for c in created],
    )
    db.add(receipt)
    await record_decision(
        db,
        subject_type="ai_schedule_suggestion",
        subject_id=suggestion.id,
        decision="accepted",
        user_id=principal.user.id,
        note=f"applied {len(created)} sprint items",
        project_id=suggestion.project_id,
        generation_batch_id=suggestion.id,
        task_type="schedule",
        prompt_version="unknown",
        generated_at=suggestion.created_at,
    )
    suggestion.accepted = True
    await db.flush()
    return {"created": created, "receipt_id": receipt.id}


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
