"""Workspace aggregation API (A24): one permission-scoped view of everything
waiting for the caller.

Categories (each with its own visibility rule and owner semantics):
- to_triage:      work items in needs_triage inside visible projects
- owned:          work items whose owner is the caller
- to_adopt:       pending AI test-case drafts in visible projects
- to_approve:     pending approval requests in visible projects
- failed_runs:    the caller's failed agent runs
- to_validate:    work items in needs_validation owned by the caller
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.models.approval import ApprovalRequest
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.test_case_draft import TestCaseDraft
from app.models.user import UserRole
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.work_items.categories import statuses_in_category


def _visible_project_condition(
    principal: WorkItemPrincipal, model: Any = WorkItem
) -> ColumnElement[bool]:
    """Project visibility for any model with a ``project_id`` column."""
    user = principal.user
    conditions = []
    if user.role != UserRole.admin.value:
        member_of = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        owned = select(Project.id).where(Project.owner_id == user.id)
        conditions.append(
            or_(
                model.project_id.in_(member_of),
                model.project_id.in_(owned),
            )
        )
    if principal.scopes.restricts_projects():
        conditions.append(model.project_id.in_(principal.scopes.projects))
    if not conditions:
        return model.id.is_not(None)  # unfiltered: always-true predicate
    if len(conditions) == 1:
        return conditions[0]
    return or_(*conditions)


async def workspace_summary(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    limit_per_category: int = 50,
) -> dict[str, Any]:
    """Aggregate the caller's actionable queues with exact counts.

    Counts are computed over the full visible set (never estimated from the
    first page); items never appear in two categories of the same family
    (to_triage/to_validate/owned are disjoint by construction of their
    predicates).
    """
    user = principal.user
    visibility = _visible_project_condition(principal)

    categories: dict[str, dict[str, Any]] = {}

    async def _collect(
        name: str,
        stmt,
        serialize,
        total: int,
    ) -> None:
        rows = (await db.execute(stmt.limit(limit_per_category))).scalars().all()
        categories[name] = {
            "total": total,
            "items": [serialize(row) for row in rows],
        }

    def _item_summary(item: WorkItem) -> dict[str, Any]:
        return {
            "id": str(item.id),
            "title": item.title,
            "status": item.status,
            "type": item.type,
            "priority": item.priority,
            "project_id": str(item.project_id) if item.project_id else None,
        }

    # --- to_triage: unowned triage work in visible projects ----------------
    triage_total = (
        await db.execute(
            select(func.count())
            .select_from(WorkItem)
            .where(WorkItem.status == "needs_triage", visibility)
        )
    ).scalar() or 0
    triage_stmt = (
        select(WorkItem)
        .where(WorkItem.status == "needs_triage", visibility)
        .order_by(WorkItem.created_at.desc())
    )
    await _collect("to_triage", triage_stmt, _item_summary, triage_total)

    # --- to_validate: caller-owned items waiting for validation ------------
    owned_validation = WorkItem.owner_id == user.id
    validate_total = (
        await db.execute(
            select(func.count())
            .select_from(WorkItem)
            .where(WorkItem.status == "needs_validation", owned_validation)
        )
    ).scalar() or 0
    validate_stmt = (
        select(WorkItem)
        .where(WorkItem.status == "needs_validation", owned_validation)
        .order_by(WorkItem.created_at.desc())
    )
    await _collect("to_validate", validate_stmt, _item_summary, validate_total)

    # --- owned: items assigned to the caller (any visible status) ----------
    owned_total = (
        await db.execute(
            select(func.count())
            .select_from(WorkItem)
            .where(
                WorkItem.owner_id == user.id,
                WorkItem.status.notin_(sorted(statuses_in_category("done"))),
            )
        )
    ).scalar() or 0
    owned_stmt = (
        select(WorkItem)
        .where(
            WorkItem.owner_id == user.id,
            WorkItem.status.notin_(sorted(statuses_in_category("done"))),
        )
        .order_by(WorkItem.created_at.desc())
    )
    await _collect("owned", owned_stmt, _item_summary, owned_total)

    # --- to_adopt: pending AI test-case drafts in visible projects ---------
    draft_visibility = _visible_project_condition(principal, TestCaseDraft)
    draft_total = (
        await db.execute(
            select(func.count())
            .select_from(TestCaseDraft)
            .where(TestCaseDraft.accepted.is_(None), draft_visibility)
        )
    ).scalar() or 0
    draft_stmt = (
        select(TestCaseDraft)
        .where(TestCaseDraft.accepted.is_(None), draft_visibility)
        .order_by(TestCaseDraft.created_at.desc())
    )
    draft_rows = (await db.execute(draft_stmt)).scalars().all()

    def _draft_summary(draft: TestCaseDraft) -> dict[str, Any]:
        return {
            "id": str(draft.id),
            "test_type": draft.test_type,
            "project_id": str(draft.project_id),
            "created_at": draft.created_at.isoformat() if draft.created_at else None,
        }

    categories["to_adopt"] = {
        "total": draft_total,
        "items": [_draft_summary(row) for row in draft_rows[:limit_per_category]],
    }

    # --- to_approve: pending approvals in visible projects ------------------
    approval_visibility = _visible_project_condition(principal, ApprovalRequest)
    approval_total = (
        await db.execute(
            select(func.count())
            .select_from(ApprovalRequest)
            .where(ApprovalRequest.status == "pending", approval_visibility)
        )
    ).scalar() or 0
    approval_stmt = (
        select(ApprovalRequest)
        .where(ApprovalRequest.status == "pending", approval_visibility)
        .order_by(ApprovalRequest.created_at.desc())
    )
    approval_rows = (await db.execute(approval_stmt)).scalars().all()

    def _approval_summary(appr: ApprovalRequest) -> dict[str, Any]:
        return {
            "id": str(appr.id),
            "title": appr.title,
            "entity_type": appr.entity_type,
            "project_id": str(appr.project_id) if appr.project_id else None,
        }

    categories["to_approve"] = {
        "total": approval_total,
        "items": [_approval_summary(row) for row in approval_rows[:limit_per_category]],
    }

    # --- failed_runs: the caller's failed agent runs ------------------------
    from app.models.agent_run import AgentRun, AgentRunStatus

    failed_total = (
        await db.execute(
            select(func.count())
            .select_from(AgentRun)
            .where(
                AgentRun.user_id == user.id,
                AgentRun.status == AgentRunStatus.failed.value,
            )
        )
    ).scalar() or 0
    failed_stmt = (
        select(AgentRun)
        .where(
            AgentRun.user_id == user.id,
            AgentRun.status == AgentRunStatus.failed.value,
        )
        .order_by(AgentRun.created_at.desc())
    )
    failed_rows = (await db.execute(failed_stmt.limit(limit_per_category))).scalars().all()

    def _run_summary(run: AgentRun) -> dict[str, Any]:
        return {
            "id": str(run.id),
            "goal": run.goal,
            "error_code": run.error_code,
            "project_id": str(run.project_id) if run.project_id else None,
        }

    categories["failed_runs"] = {
        "total": failed_total,
        "items": [_run_summary(row) for row in failed_rows],
    }

    return {
        "as_of": datetime.now().isoformat(),
        "categories": categories,
    }
