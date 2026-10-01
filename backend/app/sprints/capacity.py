"""Capacity management service and validation rules (T04).

Ensures separate semantics for humans and agents:
- Agents cannot be assigned human work hours.
- Humans cannot be assigned agent token budgets.
- All numbers must be non-negative.
- Executor must be a member of the project.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.executor_capacity import CapacityKind, ExecutorCapacity
from app.models.project import Project
from app.models.sprint import Sprint
from app.models.team import ProjectMember
from app.models.user import User, UserKind
from app.sprints.capacity_schemas import ExecutorCapacityBase


async def _validate_user_project_membership(
    db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID
) -> User:
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="用户不存在或已停用",
        )

    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    if project.owner_id == user_id:
        return user

    member = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    if member.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="该用户不是该项目的成员",
        )
    return user


def _validate_kind_metrics(user: User, data: Any) -> None:
    is_agent = user.user_kind == UserKind.agent.value

    # Humans cannot have token budget or agent concurrency
    if not is_agent:
        if getattr(data, "token_budget", None) is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="人类成员不能配置 Agent Token 预算",
            )
        if getattr(data, "max_concurrency", None) is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="人类成员不能配置 Agent 并发数",
            )
    else:
        # Agents cannot have daily work hours
        if getattr(data, "available_hours_per_day", None) is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Agent 成员不能配置人类工时",
            )
        if getattr(data, "capacity_share", None) is not None or getattr(
            data, "unavailable_dates", []
        ):
            raise HTTPException(
                status_code=422,
                detail="Agent 成员不能配置人类容量份额或不可用日期",
            )


async def upsert_executor_capacity(
    db: AsyncSession,
    project_id: uuid.UUID,
    data: ExecutorCapacityBase,
) -> ExecutorCapacity:
    user = await _validate_user_project_membership(db, project_id, data.user_id)
    _validate_kind_metrics(user, data)

    if data.sprint_id is not None:
        if data.capacity_share is not None or data.unavailable_dates:
            raise HTTPException(
                status_code=422,
                detail="容量份额和不可用日期必须配置在项目级容量",
            )
        sprint = await db.get(Sprint, data.sprint_id)
        if sprint is None or sprint.project_id != project_id:
            raise HTTPException(status_code=422, detail="迭代不存在或不属于该项目")

    # Check existing capacity record
    stmt = select(ExecutorCapacity).where(
        ExecutorCapacity.project_id == project_id,
        ExecutorCapacity.user_id == data.user_id,
        ExecutorCapacity.sprint_id == data.sprint_id,
    ).with_for_update()
    existing = (await db.execute(stmt)).scalar_one_or_none()

    kind_val = CapacityKind.agent.value if user.user_kind == UserKind.agent.value else CapacityKind.human.value

    if existing is not None:
        if (
            data.expected_revision is not None
            and data.expected_revision != existing.revision
        ):
            raise HTTPException(
                status_code=409,
                detail="容量配置已被其他人修改，请刷新后重试",
            )
        existing.available_hours_per_day = data.available_hours_per_day
        existing.max_review_slots = data.max_review_slots
        existing.capacity_share = data.capacity_share
        existing.unavailable_dates = [
            value.isoformat() for value in data.unavailable_dates
        ]
        existing.max_concurrency = data.max_concurrency
        existing.token_budget = data.token_budget
        existing.timeout_seconds_budget = data.timeout_seconds_budget
        existing.capacity_kind = kind_val
        existing.revision += 1
        record = existing
    else:
        if data.expected_revision is not None:
            raise HTTPException(
                status_code=409,
                detail="容量配置已被删除，请刷新后重试",
            )
        record = ExecutorCapacity(
            project_id=project_id,
            sprint_id=data.sprint_id,
            user_id=data.user_id,
            capacity_kind=kind_val,
            available_hours_per_day=data.available_hours_per_day,
            max_review_slots=data.max_review_slots,
            capacity_share=data.capacity_share,
            unavailable_dates=[value.isoformat() for value in data.unavailable_dates],
            max_concurrency=data.max_concurrency,
            token_budget=data.token_budget,
            timeout_seconds_budget=data.timeout_seconds_budget,
            revision=1,
        )
        db.add(record)

    await db.flush()
    await db.refresh(record)
    return record


async def list_executor_capacities(
    db: AsyncSession,
    project_id: uuid.UUID,
    sprint_id: uuid.UUID | None = None,
) -> list[ExecutorCapacity]:
    stmt = select(ExecutorCapacity).where(ExecutorCapacity.project_id == project_id)
    if sprint_id is not None:
        stmt = stmt.where(
            or_(
                ExecutorCapacity.sprint_id == sprint_id,
                ExecutorCapacity.sprint_id.is_(None),
            )
        )
    else:
        stmt = stmt.where(ExecutorCapacity.sprint_id.is_(None))
    result = await db.execute(stmt)
    return list(result.scalars().all())
