"""JR-W01: reachable status transitions for the current user.

Read-only mirror of the governed write path: the fixed
:data:`ALLOWED_TRANSITIONS` table plus the configurable workflow rules
(team scope wins over project scope per target status). Rule-derived
targets are filtered by ``role_required`` with the same wildcard
semantics as :func:`app.core.workflows.ensure_workflow_transition`
(``None``/``""``/``"any"``/caller role).

Note: the work-item write path (``ensure_configured_status_transition``)
does not enforce ``role_required`` today; this endpoint is the stricter,
role-aware view. Recorded in the execution log (JR-W01).
"""

from __future__ import annotations

import uuid

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import get_project_role
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.models.work_item import WorkItem
from app.work_items.service import ALLOWED_TRANSITIONS
from app.workflows.statuses import status_category_for


async def _rule_targets_by_scope(
    db: AsyncSession, project_id: uuid.UUID | None, team_id: uuid.UUID | None,
    current: str,
) -> list[WorkflowTransition]:
    """Active rules leaving ``current`` in the item's scope (team first)."""

    if project_id is None and team_id is None:
        return []
    scope = [WorkflowTransition.project_id == project_id]
    if team_id is not None:
        scope.append(or_(WorkflowTransition.team_id == team_id, WorkflowTransition.team_id.is_(None)))
    else:
        scope.append(WorkflowTransition.team_id.is_(None))
    stmt = select(WorkflowTransition).where(
        WorkflowTransition.entity_type == WorkflowEntityType.work_item.value,
        WorkflowTransition.from_status == current,
        WorkflowTransition.is_active.is_(True),
        and_(*scope),
    )
    rules = list((await db.execute(stmt)).scalars().all())
    # Team scope wins per target: drop project-scoped rules whose target a
    # team rule already covers.
    if team_id is not None:
        team_targets = {r.to_status for r in rules if r.team_id == team_id}
        rules = [r for r in rules if r.team_id == team_id or r.to_status not in team_targets]
    return rules


async def allowed_transitions(
    db: AsyncSession,
    user,
    work_item: WorkItem,
) -> list[dict]:
    """Targets the current user may reach from the item's status."""

    current = work_item.status
    # Fixed workflow targets are always reachable (write-path fallback).
    targets: dict[str, str] = {
        to: "default" for to in ALLOWED_TRANSITIONS.get(current, set())
    }

    rules = await _rule_targets_by_scope(db, work_item.project_id, work_item.team_id, current)
    if rules:
        role = await get_project_role(db, user, work_item.project_id)
        allowed_roles = {None, "", role, "any"}
        for rule in rules:
            if rule.role_required in allowed_roles:
                targets[rule.to_status] = "workflow_rule"

    result = []
    for to_status, source in sorted(targets.items()):
        result.append(
            {
                "to_status": to_status,
                "to_category": await status_category_for(
                    db, work_item.project_id, to_status
                ),
                "source": source,
            }
        )
    return result
