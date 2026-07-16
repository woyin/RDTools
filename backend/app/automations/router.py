"""Automation rule router."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.automations.schemas import (
    AutomationRuleCreate,
    AutomationRuleResponse,
    AutomationRuleUpdate,
    AutomationRunCreate,
    AutomationRunResponse,
)
from app.models.automation import AutomationRun, AutomationRunStatus, AutomationRule
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/automations", tags=["自动化规则"])


@router.get("/", response_model=list[AutomationRuleResponse])
async def list_automation_rules(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.settings,
            PermissionAction.view,
        )
    query = select(AutomationRule)
    if project_id:
        query = query.where(AutomationRule.project_id == project_id)
    result = await db.execute(query.order_by(AutomationRule.created_at.desc()))
    return result.scalars().all()


@router.post("/", response_model=AutomationRuleResponse, status_code=status.HTTP_201_CREATED)
async def create_automation_rule(
    data: AutomationRuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.settings,
        PermissionAction.administer,
    )
    rule = AutomationRule(**data.model_dump())
    db.add(rule)
    await db.flush()
    await db.refresh(rule)
    return rule


@router.put("/{rule_id}", response_model=AutomationRuleResponse)
async def update_automation_rule(
    rule_id: uuid.UUID,
    data: AutomationRuleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(AutomationRule).where(AutomationRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    await ensure_project_permission(
        db,
        current_user,
        rule.project_id,
        PermissionResource.settings,
        PermissionAction.administer,
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db.flush()
    await db.refresh(rule)
    return rule


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_automation_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(AutomationRule).where(AutomationRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    await ensure_project_permission(
        db,
        current_user,
        rule.project_id,
        PermissionResource.settings,
        PermissionAction.administer,
    )
    await db.delete(rule)
    await db.flush()


@router.get("/{rule_id}/runs", response_model=list[AutomationRunResponse])
async def list_automation_runs(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rule = await db.get(AutomationRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    await ensure_project_permission(
        db,
        current_user,
        rule.project_id,
        PermissionResource.settings,
        PermissionAction.view,
    )
    result = await db.execute(
        select(AutomationRun)
        .where(AutomationRun.rule_id == rule_id)
        .order_by(AutomationRun.created_at.desc())
    )
    return result.scalars().all()


@router.post("/{rule_id}/simulate", response_model=AutomationRunResponse)
async def simulate_automation_rule(
    rule_id: uuid.UUID,
    data: AutomationRunCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rule = await db.get(AutomationRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    await ensure_project_permission(
        db,
        current_user,
        rule.project_id,
        PermissionResource.settings,
        PermissionAction.administer,
    )
    run = AutomationRun(
        rule_id=rule_id,
        status=AutomationRunStatus.success.value if rule.is_active else AutomationRunStatus.skipped.value,
        event_payload=data.event_payload,
        result=f"模拟执行：当 {rule.trigger} 时执行 {rule.action}",
        executed_at=datetime.now(UTC),
    )
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run
