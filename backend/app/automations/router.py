"""Automation rule router."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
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
from app.models.execution_job import ExecutionJob
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.automations.ai_drafts import validate_ai_automation_config

router = APIRouter(prefix="/automations", tags=["自动化规则"])


@router.get("/", response_model=list[AutomationRuleResponse])
async def list_automation_rules(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        project_id,
        PermissionResource.settings,
        PermissionAction.view,
    )
    query = select(AutomationRule).where(AutomationRule.project_id == project_id)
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
    validate_ai_automation_config(data.trigger.value, data.action.value, data.action_config)
    values = data.model_dump()
    values["created_by_id"] = current_user.id
    # An AI rule is always saved as a disabled preview. The project admin
    # reviews its scope and then enables it in a separate update.
    if data.action.value == "generate_ai_draft":
        values["is_active"] = False
    rule = AutomationRule(**values)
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
    changes = data.model_dump(exclude_unset=True)
    trigger = changes.get("trigger", rule.trigger)
    action = changes.get("action", rule.action)
    trigger_value = trigger.value if hasattr(trigger, "value") else trigger
    action_value = action.value if hasattr(action, "value") else action
    action_config = changes.get("action_config", rule.action_config)
    validate_ai_automation_config(trigger_value, action_value, action_config)
    for field, value in changes.items():
        setattr(rule, field, value)
    rule.version += 1
    if rule.is_active and rule.action == "generate_ai_draft":
        from app.ai.features import ensure_ai_feature_enabled

        from json import loads

        feature_id = {
            "requirement_refinement": "requirement.refine",
            "weekly_report": "report.draft",
        }[loads(rule.action_config or "{}")["kind"]]
        await ensure_ai_feature_enabled(db, rule.project_id, feature_id)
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
    runs = list(result.scalars().all())
    if not runs:
        return runs
    from decimal import Decimal

    from app.models.ai_usage import AIUsageRecord

    job_ids = {run.job_id for run in runs if run.job_id is not None}
    usage_rows = list((await db.scalars(
        select(AIUsageRecord).where(
            AIUsageRecord.project_id == rule.project_id,
            AIUsageRecord.job_id.in_(job_ids),
        )
    )).all()) if job_ids else []
    usage_by_job = {}
    for usage in usage_rows:
        if usage.job_id is not None:
            usage_by_job.setdefault(usage.job_id, []).append(usage)
    response = []
    for run in runs:
        records = usage_by_job.get(run.job_id, []) if run.job_id is not None else []
        tokens = [record.total_tokens for record in records]
        costs = [record.cost_usd for record in records]
        row = AutomationRunResponse.model_validate(run).model_copy(update={
            "token_usage": sum(token for token in tokens if token is not None)
            if records and all(token is not None for token in tokens) else None,
            "cost_usd": str(sum((cost for cost in costs if cost is not None), Decimal(0)))
            if records and all(cost is not None for cost in costs) else None,
            "usage_unknown": any(token is None for token in tokens) or any(cost is None for cost in costs),
        })
        response.append(row)
    return response


@router.post("/{rule_id}/runs/{run_id}/cancel", response_model=AutomationRunResponse)
async def cancel_automation_run(
    rule_id: uuid.UUID,
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rule = await db.get(AutomationRule, rule_id)
    run = await db.get(AutomationRun, run_id)
    if rule is None or run is None or run.rule_id != rule_id:
        raise HTTPException(status_code=404, detail="自动化运行记录不存在")
    await ensure_project_permission(
        db, current_user, rule.project_id,
        PermissionResource.settings, PermissionAction.administer,
    )
    if run.job_id is None:
        raise HTTPException(status_code=409, detail="此运行没有可取消的后台任务")
    from app.execution.jobs import CancellationOutcome, request_cancel

    outcome = await request_cancel(db, run.job_id, run_event=False)
    if outcome == CancellationOutcome.not_found:
        raise HTTPException(status_code=404, detail="后台任务不存在")
    if outcome == CancellationOutcome.cancelled and run.status in {
        AutomationRunStatus.pending.value, AutomationRunStatus.running.value,
    }:
        run.status = AutomationRunStatus.cancelled.value
        run.result = "已取消，未生成草稿"
        run.error_code = "cancelled"
        run.executed_at = datetime.now(UTC).replace(tzinfo=None)
    await db.flush()
    await db.refresh(run)
    return run


@router.post("/{rule_id}/runs/{run_id}/retry", response_model=AutomationRunResponse)
async def retry_automation_run(
    rule_id: uuid.UUID,
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rule = await db.get(AutomationRule, rule_id)
    run = await db.get(AutomationRun, run_id)
    if rule is None or run is None or run.rule_id != rule_id:
        raise HTTPException(status_code=404, detail="自动化运行记录不存在")
    await ensure_project_permission(
        db, current_user, rule.project_id,
        PermissionResource.settings, PermissionAction.administer,
    )
    if run.job_id is None:
        raise HTTPException(status_code=409, detail="此运行没有可重试的后台任务")
    job = await db.get(ExecutionJob, run.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="后台任务不存在")
    if job.attempt_count >= 3:
        raise HTTPException(status_code=409, detail="自动化运行已达到最多三次尝试")
    from app.execution.retry import retry_failed_job
    from app.work_items.access import WorkItemPrincipal

    await retry_failed_job(
        db, WorkItemPrincipal.from_request(current_user), run.job_id,
        auto=False, backoff_seconds=0,
    )
    run.status = AutomationRunStatus.pending.value
    run.result = "已排入重试队列"
    run.error_code = None
    run.executed_at = None
    await db.flush()
    await db.refresh(run)
    return run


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
    if rule.action == "generate_ai_draft":
        raise HTTPException(status_code=422, detail="AI 草稿规则通过真实事项事件或每周队列运行；此接口只提供动作预览")
    run = AutomationRun(
        rule_id=rule_id,
        status=AutomationRunStatus.skipped.value,
        event_payload=None,
        result=f"模拟预览：当 {rule.trigger} 时执行 {rule.action}；未执行动作，也未修改数据。",
        executed_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run
