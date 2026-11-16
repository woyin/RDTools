"""Queue and execute project-scoped AI automation drafts."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any, NamedTuple

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.prompt_versions import REQUIREMENT_REFINE_VERSION
from app.ai.features import ensure_ai_feature_enabled
from app.ai.status import ai_status
from app.core.permissions import ensure_project_permission
from app.models.automation import AutomationAction, AutomationRun, AutomationRunStatus, AutomationRule
from app.models.execution_job import ExecutionJob, ExecutionJobAction
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.work_items.access import WorkItemPrincipal


AI_DRAFT_CONFIG = {
    "requirement_refinement": "requirement.refine",
    "weekly_report": "report.draft",
}


def validate_ai_automation_config(trigger: str, action: str, action_config: str | None) -> None:
    if action != AutomationAction.generate_ai_draft.value:
        if trigger in {"work_item_created", "work_item_updated", "weekly_schedule"}:
            raise HTTPException(status_code=422, detail="AI 草稿触发器必须使用 AI 草稿动作")
        return
    if trigger not in {"work_item_created", "work_item_updated", "weekly_schedule"}:
        raise HTTPException(status_code=422, detail="AI 草稿仅支持事项变更或每周定时触发")
    try:
        config = json.loads(action_config or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="AI 自动化配置必须是 JSON") from exc
    if not isinstance(config, dict) or set(config) != {"kind"}:
        raise HTTPException(status_code=422, detail="AI 自动化配置只允许指定 kind")
    expected = "weekly_report" if trigger == "weekly_schedule" else "requirement_refinement"
    if config.get("kind") != expected:
        raise HTTPException(status_code=422, detail=f"{trigger} 触发器需要 kind={expected}")


def automation_idempotency_key(dedupe_key: str) -> str:
    digest = hashlib.sha256(dedupe_key.encode("utf-8")).hexdigest()
    return f"ai-automation:{digest}"


async def enqueue_ai_automation(
    db: AsyncSession,
    *,
    rule: AutomationRule,
    trigger: str,
    source_ref: str,
    source_revision: int | None,
    dedupe_key: str,
    scheduled_for: datetime | None = None,
    extra_payload: dict | None = None,
) -> bool:
    """Persist a job and pending run atomically; repeated sources are no-ops."""
    if not rule.is_active or rule.action != AutomationAction.generate_ai_draft.value:
        return False
    config = json.loads(rule.action_config or "{}")
    validate_ai_automation_config(rule.trigger, rule.action, rule.action_config)
    if trigger != rule.trigger:
        return False
    key = automation_idempotency_key(dedupe_key)
    when = scheduled_for or datetime.now(UTC)
    payload = {
        "kind": "ai_automation",
        "project_id": str(rule.project_id),
        "scheduled_for": when.astimezone(UTC).isoformat(),
        "rule_id": str(rule.id),
        "rule_version": rule.version,
        "trigger": trigger,
        "draft_kind": config["kind"],
        "source_ref": source_ref,
        "source_revision": source_revision,
        "reviewer_id": str(rule.created_by_id) if rule.created_by_id else None,
        "dedupe_key": dedupe_key,
    }
    if extra_payload:
        payload.update(extra_payload)
    job = ExecutionJob(
        project_id=rule.project_id,
        action=ExecutionJobAction.scheduled_task.value,
        idempotency_key=key,
        payload=payload,
        lineage_status="system",
    )
    try:
        async with db.begin_nested():
            db.add(job)
            await db.flush()
            run = AutomationRun(
                rule_id=rule.id,
                status=AutomationRunStatus.pending.value,
                event_payload=json.dumps({"trigger": trigger, "source_ref": source_ref}),
                result="等待后台处理",
                idempotency_key=key,
                job_id=job.id,
                reviewer_id=rule.created_by_id,
                source_ref=source_ref,
                source_revision=source_revision,
                rule_version=rule.version,
            )
            db.add(run)
            await db.flush()
    except IntegrityError:
        return False
    return True


async def enqueue_work_item_automation(
    db: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    work_item_id: uuid.UUID,
    revision: int,
    trigger: str,
    entrypoint: str,
) -> int:
    if project_id is None or trigger not in {"work_item_created", "work_item_updated"}:
        return 0
    # Adoption itself is a human confirmation step; its resulting write must
    # not recursively create another automated draft.
    if entrypoint.startswith("ai_") or entrypoint == "automation":
        return 0
    rules = list((await db.scalars(
        select(AutomationRule).where(
            AutomationRule.project_id == project_id,
            AutomationRule.trigger == trigger,
            AutomationRule.action == AutomationAction.generate_ai_draft.value,
            AutomationRule.is_active.is_(True),
        )
    )).all())
    created = 0
    for rule in rules:
        created += int(await enqueue_ai_automation(
            db,
            rule=rule,
            trigger=trigger,
            source_ref=f"work_item:{work_item_id}",
            source_revision=revision,
            dedupe_key=f"{rule.id}:{rule.version}:{trigger}:{work_item_id}:{revision}",
        ))
    return created


async def mark_ai_automation_cancelled(db: AsyncSession, payload: dict) -> None:
    key = payload.get("dedupe_key")
    if not isinstance(key, str):
        return
    run = await db.scalar(select(AutomationRun).where(
        AutomationRun.idempotency_key == automation_idempotency_key(key),
    ))
    if run is not None and run.status in {
        AutomationRunStatus.pending.value, AutomationRunStatus.running.value,
    }:
        run.status = AutomationRunStatus.cancelled.value
        run.result = "已取消，未生成草稿"
        run.executed_at = datetime.now(UTC).replace(tzinfo=None)


async def mark_ai_automation_running(db: AsyncSession, payload: dict) -> None:
    key = payload.get("dedupe_key")
    if not isinstance(key, str):
        return
    run = await db.scalar(select(AutomationRun).where(
        AutomationRun.idempotency_key == automation_idempotency_key(key),
    ))
    if run is not None and run.status == AutomationRunStatus.pending.value:
        run.status = AutomationRunStatus.running.value
        run.result = "正在生成草稿"

class _RunOutcome(NamedTuple):
    """Terminal outcome of an automation run that produced no draft."""

    status: str
    result: str
    error_code: str | None


def _finish_run(run: AutomationRun, outcome: _RunOutcome) -> AutomationRun:
    """Record a terminal outcome on the run and stamp when it happened."""
    run.status = outcome.status
    run.result = outcome.result
    run.error_code = outcome.error_code
    run.executed_at = datetime.now(UTC).replace(tzinfo=None)
    return run


def _rule_change_outcome(rule: AutomationRule, payload: dict) -> _RunOutcome | None:
    """Skip outcome when the live rule no longer matches the enqueued snapshot."""
    if not rule.is_active or rule.version != payload.get("rule_version"):
        return _RunOutcome(
            AutomationRunStatus.skipped.value,
            "规则已停用或版本已更新",
            "automation_rule_changed",
        )
    validate_ai_automation_config(rule.trigger, rule.action, rule.action_config)
    config = json.loads(rule.action_config or "{}")
    if payload.get("trigger") != rule.trigger or payload.get("draft_kind") != config.get("kind"):
        return _RunOutcome(
            AutomationRunStatus.skipped.value,
            "规则触发器或草稿类型已变化",
            "automation_rule_changed",
        )
    return None


async def _active_rule_reviewer(db: AsyncSession, rule: AutomationRule) -> User | None:
    """Load the rule author, or None when they are gone or inactive."""
    reviewer_id = rule.created_by_id
    reviewer = await db.get(User, reviewer_id) if reviewer_id is not None else None
    if reviewer is None or not reviewer.is_active:
        return None
    return reviewer


async def _draft_access_ok(
    db: AsyncSession,
    rule: AutomationRule,
    reviewer: User,
    *,
    draft_kind: object,
    feature_id: str,
) -> bool:
    """Check the live feature switch and the reviewer draft permissions."""
    try:
        await ensure_ai_feature_enabled(db, rule.project_id, feature_id)
        await ensure_project_permission(
            db, reviewer, rule.project_id,
            PermissionResource.projects, PermissionAction.view,
        )
        if draft_kind == "requirement_refinement":
            await ensure_project_permission(
                db, reviewer, rule.project_id,
                PermissionResource.work_items, PermissionAction.create,
            )
    except HTTPException:
        return False
    return True


async def _generate_draft(
    db: AsyncSession,
    job: ExecutionJob,
    payload: dict,
    rule: AutomationRule,
    reviewer: User,
    *,
    draft_kind: object,
    feature_id: str,
) -> tuple[Any, Any]:
    """Generate the configured draft and return the model plus the draft.

    The draft is None when the source moved on and no draft was generated.
    """
    from app.ai.service import get_ai_service

    base_service = get_ai_service()
    model = getattr(base_service.provider, "model", None)
    if draft_kind == "requirement_refinement":
        draft = await _generate_requirement_draft(
            db,
            job,
            payload,
            rule,
            reviewer,
            feature_id=feature_id,
            model=model,
            base_service=base_service,
        )
    else:
        draft = await _generate_report_draft(
            db,
            job,
            payload,
            rule,
            reviewer,
            feature_id=feature_id,
            model=model,
            base_service=base_service,
        )
    return model, draft


async def _generate_requirement_draft(
    db: AsyncSession,
    job: ExecutionJob,
    payload: dict,
    rule: AutomationRule,
    reviewer: User,
    *,
    feature_id: str,
    model: Any,
    base_service: Any,
) -> Any | None:
    """Revalidate the source work item, then generate one refinement draft."""
    from app.ai.providers.base import AIUsageContext, bind_usage_context
    from app.ai.service import AIService
    from app.models.work_item import WorkItem
    from app.work_items.ai_requirement_drafts import create_refinement_draft

    source = str(payload.get("source_ref") or "")
    try:
        prefix, raw_id = source.split(":", 1)
        work_item_id = uuid.UUID(raw_id) if prefix == "work_item" else None
    except ValueError:
        work_item_id = None
    if work_item_id is None:
        raise ValueError("automation_source_invalid")
    item = await db.get(WorkItem, work_item_id)
    if (
        item is None or item.project_id != rule.project_id
        or item.revision != payload.get("source_revision")
    ):
        return None
    context = AIUsageContext(
        project_id=rule.project_id,
        user_id=reviewer.id,
        task_type="requirement_refinement",
        feature_id=feature_id,
        model_name=model,
        subject_id=str(item.id),
        work_item_id=item.id,
        job_id=job.id,
        prompt_version=REQUIREMENT_REFINE_VERSION,
    )
    provider = bind_usage_context(base_service.provider, context)
    scoped_service = AIService(provider=provider, usage_context=context)
    return await create_refinement_draft(
        db,
        WorkItemPrincipal.from_request(reviewer),
        item.id,
        ai_service=scoped_service,
        generation_model=model,
    )


async def _generate_report_draft(
    db: AsyncSession,
    job: ExecutionJob,
    payload: dict,
    rule: AutomationRule,
    reviewer: User,
    *,
    feature_id: str,
    model: Any,
    base_service: Any,
) -> Any:
    """Generate the weekly project report draft for the enqueued window."""
    from app.ai.providers.base import AIUsageContext, bind_usage_context
    from app.ai.service import AIService
    from app.core.config import get_settings
    from app.reports.draft_jobs import create_sync_project_report_draft

    window_start = datetime.fromisoformat(str(payload["week_start"])).date()
    window_end = datetime.fromisoformat(str(payload["week_end"])).date()
    context = AIUsageContext(
        project_id=rule.project_id,
        user_id=reviewer.id,
        task_type="project_report_weekly",
        feature_id=feature_id,
        model_name=model,
        subject_id=str(payload["source_ref"]),
        job_id=job.id,
        prompt_version="project-report.v1",
    )
    scoped_service = AIService(
        provider=bind_usage_context(base_service.provider, context),
        usage_context=context,
    )
    setattr(scoped_service, "automation_job_id", job.id)
    return await create_sync_project_report_draft(
        db,
        project_id=rule.project_id,
        user=reviewer,
        report_type="weekly",
        date_from=window_start,
        date_to=window_end,
        ai_service=scoped_service,
        timeout_seconds=get_settings().ai.draft_timeout_seconds,
    )


async def _load_run_and_rule(
    db: AsyncSession, payload: dict
) -> tuple[AutomationRun, AutomationRule | None]:
    """Load the queued automation run plus the rule snapshot it refers to."""
    key = payload.get("dedupe_key")
    if not isinstance(key, str):
        raise ValueError("automation_dedupe_key_missing")
    run = await db.scalar(select(AutomationRun).where(
        AutomationRun.idempotency_key == automation_idempotency_key(key),
    ))
    if run is None:
        raise ValueError("automation_run_missing")
    rule = await db.get(AutomationRule, uuid.UUID(str(payload.get("rule_id"))))
    return run, rule


async def execute_ai_automation(db: AsyncSession, job: ExecutionJob) -> AutomationRun:
    """Revalidate live rule, actor, feature and source before generating."""
    payload = job.payload if isinstance(job.payload, dict) else {}
    run, rule = await _load_run_and_rule(db, payload)
    if rule is None or rule.project_id != job.project_id:
        return _finish_run(run, _RunOutcome(
            AutomationRunStatus.skipped.value,
            "规则已删除或项目范围已变化",
            "automation_rule_missing",
        ))
    changed = _rule_change_outcome(rule, payload)
    if changed is not None:
        return _finish_run(run, changed)
    if not ai_status()["configured"]:
        return _finish_run(run, _RunOutcome(
            AutomationRunStatus.failed.value,
            "模型未配置，未生成草稿",
            "ai_not_configured",
        ))
    reviewer = await _active_rule_reviewer(db, rule)
    if reviewer is None:
        return _finish_run(run, _RunOutcome(
            AutomationRunStatus.skipped.value,
            "审阅人不可用，未生成草稿",
            "automation_reviewer_unavailable",
        ))
    draft_kind = payload.get("draft_kind")
    feature_id = AI_DRAFT_CONFIG.get(str(draft_kind))
    if feature_id is None:
        raise ValueError("automation_draft_kind_invalid")
    if not await _draft_access_ok(
        db, rule, reviewer, draft_kind=draft_kind, feature_id=feature_id
    ):
        return _finish_run(run, _RunOutcome(
            AutomationRunStatus.skipped.value,
            "项目权限或 AI 功能开关已变化，未生成草稿",
            "automation_authorization_changed",
        ))

    model, draft = await _generate_draft(
        db,
        job,
        payload,
        rule,
        reviewer,
        draft_kind=draft_kind,
        feature_id=feature_id,
    )
    if draft is None:
        return _finish_run(run, _RunOutcome(
            AutomationRunStatus.skipped.value,
            "事项已变化，旧版本草稿未生成",
            "automation_source_changed",
        ))

    await db.refresh(job)
    if job.cancel_requested:
        await db.delete(draft)
        return _finish_run(run, _RunOutcome(
            AutomationRunStatus.cancelled.value,
            "运行期间取消，草稿未保留",
            "cancelled",
        ))
    run.status = AutomationRunStatus.success.value
    run.draft_id = draft.id
    run.model_name = model
    run.result = "已生成待审阅草稿"
    run.error_code = None
    run.executed_at = datetime.now(UTC).replace(tzinfo=None)
    return run
