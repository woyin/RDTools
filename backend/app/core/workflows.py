"""Workflow transition checks."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import get_project_role
from app.models.user import User
from app.models.workflow import WorkflowEntityType, WorkflowTransition


async def ensure_workflow_transition(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID | None,
    entity_type: WorkflowEntityType,
    from_status: str | None,
    to_status: str | None,
) -> None:
    """Validate a status change against the project's workflow rules.

    Open by default: if the project defines no rules for this entity type the
    transition is allowed. When rules exist, the exact (from, to) pair must be
    covered by an active rule (else 409), and the user's project role must
    satisfy at least one matching rule's ``role_required`` — ``None``/``""``/
    ``"any"`` act as wildcards (else 403).
    """
    if not to_status or from_status == to_status:
        return

    rules_result = await db.execute(
        select(WorkflowTransition).where(
            WorkflowTransition.project_id == project_id,
            WorkflowTransition.entity_type == entity_type.value,
        )
    )
    rules = list(rules_result.scalars().all())
    if not rules:
        return

    matched = [
        rule
        for rule in rules
        if rule.from_status == from_status
        and rule.to_status == to_status
        and rule.is_active
    ]
    if not matched:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前状态流转未被工作流规则允许",
        )

    role = await get_project_role(db, user, project_id)
    allowed_roles = {None, "", role, "any"}
    if not any(rule.role_required in allowed_roles for rule in matched):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前角色不满足该状态流转要求",
        )
