"""Automation trigger service."""

import contextvars
import json
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import ApprovalRequest
from app.models.automation import AutomationAction, AutomationRun, AutomationRunStatus, AutomationRule
from app.models.legacy_id_map import LegacyIdMap
from app.models.project import Project
from app.models.release import Release
from app.models.user import User
from app.models.test_run import TestRun
from app.models.work_item import WorkItem
from app.notifications.service import create_notification
from app.core.observability.logging import get_logger
from app.work_items.commands import assign_backlog_tail_rank
from app.work_items.keys import allocate_work_item_number, record_key_alias
from app.work_items.status import (
    WorkItemStatusConflict,
    WorkItemStatusRejected,
    change_work_item_status,
)

logger = get_logger("app.automations.service")


class _SystemActor:
    """Identity for automation-driven transitions (no human user)."""

    id: uuid.UUID | None = None
    actor_type: str = "system"


# Re-entrancy guard: an automation action itself fires domain events; this
# stops an event from recursively re-triggering the same (project, trigger)
# pair within one in-flight execution chain.
_active_triggers: contextvars.ContextVar[frozenset[tuple[uuid.UUID, str]]] = (
    contextvars.ContextVar("automation_active_triggers", default=frozenset())
)


STATUS_TARGETS: dict[str, tuple[type[Any], set[str]]] = {
    "approval": (ApprovalRequest, {"pending", "approved", "rejected", "cancelled"}),
    "release": (Release, {"planning", "in_progress", "ready", "released", "cancelled"}),
    "test_run": (TestRun, {"planned", "in_progress", "completed", "blocked", "cancelled"}),
}

# JR-M06: the retired issue entity still rules matching automations, but
# its id resolves through legacy_id_map and the status maps to the M05
# work-item vocabulary, then goes through the governed work-item path.
_LEGACY_ISSUE_STATUS_MAP: dict[str, str] = {
    "open": "needs_triage",
    "triaged": "needs_triage",
    "reopened": "needs_triage",
    "in_progress": "in_progress",
    "in_review": "needs_validation",
    "resolved": "done",
    "closed": "closed",
}


async def trigger_automations(
    db: AsyncSession,
    project_id: uuid.UUID,
    trigger: str,
    event_payload: str,
    actor_id: uuid.UUID | None = None,
) -> list[AutomationRun]:
    result = await db.execute(
        select(AutomationRule).where(
            AutomationRule.project_id == project_id,
            AutomationRule.trigger == trigger,
            AutomationRule.is_active.is_(True),
        )
    )
    rules = result.scalars().all()
    runs = []
    logger.info(
        "Triggering automations: project=%s trigger=%s rules=%d",
        project_id,
        trigger,
        len(rules),
        extra={
            "project_id": str(project_id),
            "trigger": trigger,
            "rule_count": len(rules),
        },
    )
    active = _active_triggers.get()
    trigger_key = (project_id, trigger)
    if trigger_key in active:
        logger.info(
            "Skipping recursive automation trigger: project=%s trigger=%s",
            project_id,
            trigger,
            extra={"project_id": str(project_id), "trigger": trigger},
        )
        return runs
    token = _active_triggers.set(active | {trigger_key})
    try:
        for rule in rules:
            try:
                action_result = await _execute_action(db, rule, event_payload, actor_id)
            except Exception as exc:  # noqa: BLE001
                logger.exception("automation rule %s failed", rule.id)
                runs.append(AutomationRun(
                    rule_id=rule.id,
                    status=AutomationRunStatus.failed.value,
                    event_payload=event_payload,
                    result=f"执行失败：{exc}",
                    executed_at=datetime.now(UTC),
                ))
                continue
            if action_result is not None and action_result.startswith("失败："):
                # A business rejection is a visible failure, never success.
                run_status = AutomationRunStatus.failed.value
            elif action_result:
                run_status = AutomationRunStatus.success.value
            else:
                run_status = AutomationRunStatus.skipped.value
            runs.append(AutomationRun(
                rule_id=rule.id,
                status=run_status,
                event_payload=event_payload,
                result=action_result or f"已跳过：{rule.name}",
                executed_at=datetime.now(UTC),
            ))
        if runs:
            await db.flush()
        return runs
    finally:
        _active_triggers.reset(token)


async def _create_issue_action(
    db: AsyncSession, rule: AutomationRule, event_payload: str, actor_id: uuid.UUID | None
) -> str | None:
    if not actor_id:
        return None
    # JR-M06: 自动化建单改为创建 type=bug 的工作事项（编号/键/排序与
    # Web 创建路径一致）。
    item = WorkItem(
        project_id=rule.project_id,
        number=await allocate_work_item_number(db, rule.project_id),
        type="bug",
        title=f"[自动化] {rule.name}",
        description=f"由自动化规则触发。\n事件：{event_payload}\n配置：{rule.action_config or '无'}",
        status="needs_triage",
        priority="high",
        reporter_id=actor_id,
    )
    db.add(item)
    await db.flush()
    await assign_backlog_tail_rank(db, item, rule.project_id)
    key = f"{await _project_key(db, rule.project_id)}-{item.number}"
    await record_key_alias(db, item.id, key)
    return f"已创建缺陷工作事项：{key}"


async def _create_approval_action(
    db: AsyncSession, rule: AutomationRule, event_payload: str, actor_id: uuid.UUID | None
) -> str | None:
    if not actor_id:
        return None
    db.add(
        ApprovalRequest(
            project_id=rule.project_id,
            entity_type="custom",
            title=f"[自动化] {rule.name}",
            description=f"由自动化规则触发。\n事件：{event_payload}\n配置：{rule.action_config or '无'}",
            requester_id=actor_id,
        )
    )
    return "已创建审批请求"


async def _notify_owner_action(
    db: AsyncSession, rule: AutomationRule, event_payload: str, actor_id: uuid.UUID | None
) -> str:
    await create_notification(
        db,
        rule.project_id,
        f"[自动化] {rule.name}",
        f"自动化规则触发通知。\n事件：{event_payload}\n配置：{rule.action_config or '无'}",
        actor_id,
    )
    return "已创建通知记录"


async def _execute_action(
    db: AsyncSession,
    rule: AutomationRule,
    event_payload: str,
    actor_id: uuid.UUID | None,
) -> str | None:
    handlers = {
        AutomationAction.create_issue.value: lambda db, rule, payload, actor: _create_issue_action(db, rule, payload, actor),
        AutomationAction.create_approval.value: lambda db, rule, payload, actor: _create_approval_action(db, rule, payload, actor),
        AutomationAction.notify_owner.value: lambda db, rule, payload, actor: _notify_owner_action(db, rule, payload, actor),
        AutomationAction.generate_ai_summary.value: lambda db, rule, payload, _actor: _generate_summary(db, rule, payload),
        AutomationAction.update_status.value: lambda db, rule, _payload, _actor: _update_status(db, rule),
    }
    handler = handlers.get(rule.action)
    if handler is None:
        return None
    return await handler(db, rule, event_payload, actor_id)


async def _project_key(db: AsyncSession, project_id: uuid.UUID) -> str:
    project = await db.get(Project, project_id)
    return project.key if project else "AUTO"


def _action_config(rule: AutomationRule) -> dict[str, Any] | None:
    if not rule.action_config:
        return None
    try:
        data = json.loads(rule.action_config)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _status_target_params(
    config: dict[str, Any], allowed_statuses: set[str]
) -> tuple[uuid.UUID, str] | None:
    """Parse entity_id + target status from config; None when invalid."""
    try:
        entity_id = uuid.UUID(str(config.get("entity_id")))
    except ValueError:
        return None
    status = str(config.get("status") or config.get("to_status") or "")
    if status not in allowed_statuses:
        return None
    return entity_id, status


async def _update_status(db: AsyncSession, rule: AutomationRule) -> str | None:
    """Apply the status change configured on an update_status rule."""
    config = _action_config(rule)
    if not config:
        return None

    entity_type = str(config.get("entity_type") or "")
    if entity_type in ("work_item", "issue"):
        # JR-M06: "issue" 规则继续生效——旧 issue id 经 legacy_id_map
        # 解析到合并后的工作事项，旧状态值映射到 M05 词汇表，再走与
        # work_item 相同的受治理路径（workflow + CAS）。
        target = await _work_item_status_target(db, entity_type, config)
        if target is None:
            return None
        item_id, status = target
        return await _set_work_item_status(db, rule, item_id, status)

    return await _apply_entity_status(db, rule, entity_type, config)


async def _work_item_status_target(
    db: AsyncSession, entity_type: str, config: dict[str, Any]
) -> tuple[uuid.UUID, str] | None:
    """Resolve the work item and status a work_item/issue rule targets."""
    if entity_type == "issue":
        return await _legacy_issue_status_target(db, config)
    status = str(config.get("status") or config.get("to_status") or "")
    try:
        item_id = uuid.UUID(str(config.get("entity_id")))
    except ValueError:
        return None
    if not status:
        return None
    return item_id, status


async def _legacy_issue_status_target(
    db: AsyncSession, config: dict[str, Any]
) -> tuple[uuid.UUID, str] | None:
    """Map a retired issue rule onto its merged work item and M05 status."""
    raw_status = str(config.get("status") or config.get("to_status") or "")
    if raw_status not in _LEGACY_ISSUE_STATUS_MAP:
        return None
    status = _LEGACY_ISSUE_STATUS_MAP[raw_status]
    try:
        legacy_id = uuid.UUID(str(config.get("entity_id")))
    except ValueError:
        return None
    item_id = await db.scalar(
        select(LegacyIdMap.work_item_id).where(
            LegacyIdMap.entity_type == "issue",
            LegacyIdMap.legacy_id == legacy_id,
        )
    )
    if not status or item_id is None:
        return None
    return item_id, status


async def _apply_entity_status(
    db: AsyncSession,
    rule: AutomationRule,
    entity_type: str,
    config: dict[str, Any],
) -> str | None:
    """Apply the status change for approval/release/test_run entities."""
    target = STATUS_TARGETS.get(entity_type)
    if not target:
        return None

    model, allowed_statuses = target
    params = _status_target_params(config, allowed_statuses)
    if params is None:
        return None
    entity_id, status = params

    entity = await db.get(model, entity_id)
    if not entity or entity.project_id != rule.project_id:
        return None

    old_status = entity.status
    entity.status = status
    return f"已更新 {entity_type} 状态：{old_status}->{status}"


async def _set_work_item_status(
    db: AsyncSession, rule: AutomationRule, item_id: uuid.UUID, status: str
) -> str | None:
    """Apply a status change through the governed work-item use case.

    Work items never bypass the governed path: workflow rules and the
    version CAS apply to automations exactly like Web/MCP.
    """

    item = await db.get(WorkItem, item_id)
    if not item or item.project_id != rule.project_id:
        return None
    old_status = item.status
    try:
        updated = await change_work_item_status(
            db,
            cast(User, _SystemActor()),
            item_id,
            status,
            work_item=item,
            check_permission=False,
            entrypoint="automation",
            actor_type="system",
        )
    except WorkItemStatusRejected as exc:
        return f"失败：{exc}"
    except WorkItemStatusConflict:
        return "失败：事项已被其他人更新"
    return f"已更新 work_item 状态：{old_status}->{updated.status}"


async def _generate_summary(
    db: AsyncSession,
    rule: AutomationRule,
    event_payload: str,
) -> str | None:
    config = _action_config(rule) or {}
    if config.get("entity_type") == "test_run" and config.get("entity_id"):
        try:
            test_run_id = uuid.UUID(str(config["entity_id"]))
        except ValueError:
            return None
        test_run = await db.get(TestRun, test_run_id)
        if not test_run or test_run.project_id != rule.project_id:
            return None
        test_run.summary = f"自动化摘要：{rule.name}\n事件：{event_payload}"
        return "已写入测试运行摘要"

    await create_notification(
        db,
        rule.project_id,
        f"[自动化摘要] {rule.name}",
        f"事件摘要：{event_payload}\n配置：{rule.action_config or '无'}",
    )
    return "已创建摘要通知"
