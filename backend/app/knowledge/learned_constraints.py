"""Learned constraint service (K01, R25): capture, list, and format."""

from __future__ import annotations

import uuid

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learned_constraint import (
    ConstraintCategory,
    ConstraintStatus,
    LearnedConstraint,
)


class LearnedConstraintCreate(BaseModel):
    category: ConstraintCategory = ConstraintCategory.code_style
    constraint_text: str
    anti_pattern_example: str | None = None
    source_work_item_id: uuid.UUID | None = None


class LearnedConstraintResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    category: str
    constraint_text: str
    anti_pattern_example: str | None
    source_work_item_id: uuid.UUID | None
    status: str

    model_config = {"from_attributes": True}


async def capture_rejection_constraint(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    data: LearnedConstraintCreate,
) -> LearnedConstraint:
    """Persist one constraint distilled from a human rejection (K01)."""
    constraint = LearnedConstraint(
        project_id=project_id,
        category=(
            data.category.value
            if isinstance(data.category, ConstraintCategory)
            else data.category
        ),
        constraint_text=data.constraint_text.strip(),
        anti_pattern_example=(
            data.anti_pattern_example.strip()
            if data.anti_pattern_example
            else None
        ),
        source_work_item_id=data.source_work_item_id,
        status=ConstraintStatus.active.value,
    )
    if not constraint.constraint_text:
        raise ValueError("constraint_text must not be empty")
    db.add(constraint)
    await db.flush()
    return constraint


async def list_active_constraints(
    db: AsyncSession, project_id: uuid.UUID
) -> list[LearnedConstraint]:
    stmt = (
        select(LearnedConstraint)
        .where(
            LearnedConstraint.project_id == project_id,
            LearnedConstraint.status == ConstraintStatus.active.value,
        )
        .order_by(LearnedConstraint.created_at)
    )
    return list((await db.execute(stmt)).scalars().all())


def format_constraints_as_rules(constraints: list[LearnedConstraint]) -> list[str]:
    """Render constraints as injectable system rules for agent prompts."""
    rules: list[str] = []
    for c in constraints:
        rule = f"[{c.category}] {c.constraint_text}"
        if c.anti_pattern_example:
            rule += f"（反面示例：{c.anti_pattern_example}）"
        rules.append(rule)
    return rules


async def get_context_constraints(
    db: AsyncSession, project_id: uuid.UUID
) -> list[str]:
    """Convenience hook for AIContextManager: active rules for a project."""
    constraints = await list_active_constraints(db, project_id)
    return format_constraints_as_rules(constraints)


async def archive_constraint(
    db: AsyncSession, constraint_id: uuid.UUID
) -> LearnedConstraint | None:
    constraint = await db.get(LearnedConstraint, constraint_id)
    if constraint is None:
        return None
    constraint.status = ConstraintStatus.archived.value
    await db.flush()
    return constraint
