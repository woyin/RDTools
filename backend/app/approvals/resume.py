"""ADR-0002 suspended-step resume.

When an approval that gates an agent tool is decided `approved`,
`decide_approval` schedules `resume_agent_run` as a background task. This
re-executes ONLY the approved tool step against the persisted run state,
appends a new `AgentRunStep`, and sets the run to `completed` (or `failed`
with a structured `error_code` per ADR-0002 decision 5). The LLM/runtime is
NOT re-invoked, and the original approval decision is never modified.

Only explicitly registered resumable tools may be resumed; a structured
tool result that reports `error` fails the run instead of completing it.
"""
from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.errors import AgentError, classify_exception
from app.ai.agents.tools import get_tool
from app.ai.service import AIService
from app.audit_logs.service import AuditService
from app.execution.jobs import JobLease, JobLeaseError
from app.execution.redaction import redact_execution_text
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.agent_run import AgentRunStep
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.user import User

logger = logging.getLogger("app.approvals.resume")

#: Tools whose paused step may be re-executed on approval. Anything else is
#: recorded as a failure instead of being blindly re-run (the old behavior
#: re-ran open_pr no matter which tool had been approved).
RESUMABLE_TOOLS = frozenset(
    {
        "open_pr",
        "create_work_item",
        "assign_work_item",
        "update_work_item_status",
        "create_test_case",
    }
)


def _parse_open_pr_args(description: str | None) -> dict:
    """Recover legacy open_pr arguments from the approval description.

    Kept for存量 approvals whose payload predates the structured record.
    The description is written by `_drive_existing_run` in the format:
        工具: open_pr
        参数: {...json...}
        推理: ...
    """
    if not description:
        return {}
    for line in description.splitlines():
        line = line.strip()
        if line.startswith("参数:"):
            payload = line[len("参数:"):].strip()
            try:
                return json.loads(payload)
            except json.JSONDecodeError:
                logger.warning("resume: could not parse legacy open_pr arguments")
                return {}
    return {}


def _extract_resume_action(
    approval: ApprovalRequest,
) -> tuple[str | None, dict | None]:
    """Return ``(tool_name, arguments)`` from the persisted record, or None.

    The structured payload ({"tool", "arguments"}) is authoritative; legacy
    approvals fall back to parsing the open_pr description text.
    """
    payload = getattr(approval, "payload", None)
    tool_name: str | None = None
    arguments: dict | None = None
    if isinstance(payload, dict):
        candidate = payload.get("tool")
        if isinstance(candidate, str):
            tool_name = candidate
        if isinstance(payload.get("arguments"), dict):
            arguments = payload["arguments"]
    if arguments is None:
        legacy = _parse_open_pr_args(approval.description)
        if legacy:
            tool_name = tool_name or "open_pr"
            arguments = legacy
    if tool_name is None or not isinstance(arguments, dict):
        return None, None
    return tool_name, arguments


def _missing_required_arguments(tool, arguments: dict) -> list[str]:
    """Validate the tool's registered required parameters against the args."""
    schema = getattr(tool, "parameters", None)
    if not isinstance(schema, dict):
        return []
    required = schema.get("required", [])
    return [name for name in required if name not in arguments]


def _classify_result(tool_name: str, observation: str) -> tuple[str, str, bool]:
    """Classify a tool observation into (persisted_text, error_code, failed).

    Tools report domain failures as structured ``{"error": ...}`` results;
    such a result must fail the run, never complete it. A successful open_pr
    result is explicitly marked ``local_only`` — the slice commits to a
    sandbox branch and has not created a provider PR.
    """
    try:
        result = json.loads(observation) if isinstance(observation, str) else observation
    except (json.JSONDecodeError, TypeError):
        return observation, "", False
    if not isinstance(result, dict):
        return observation, "", False
    if "error" in result:
        return observation, "tool_error", True
    if tool_name == "open_pr":
        result["local_only"] = True
        return json.dumps(result, ensure_ascii=False), "", False
    return observation, "", False


async def _mark_failed(
    session: AsyncSession,
    run: AgentRun,
    channel: str,
    *,
    error_code: str,
    answer: str,
    lease: JobLease | None = None,
) -> None:
    """Mark the run failed with a structured error code (ADR-0002)."""
    from app.execution.events_stream import append_run_event, commit_and_publish_run_events

    if lease is not None:
        await lease.ensure_current(session, lock=True)
    run.status = AgentRunStatus.failed.value
    run.error_code = error_code
    run.answer = answer
    run.finished_at = datetime.now(UTC).replace(tzinfo=None)
    attempt = max(1, run.attempt)
    if lease is not None:
        from app.models.execution_job import ExecutionJob

        attempt = max(1, await session.scalar(
            select(ExecutionJob.attempt_count).where(ExecutionJob.id == lease.job_id)
        ) or attempt)
    await append_run_event(
        session, run_id=run.id, type="error",
        payload={"status": run.status, "message": answer, "error_code": error_code},
        attempt=attempt,
    )
    await commit_and_publish_run_events(session)


async def _seed_workspace_cache(
    service: AIService, workspace_path: str, project_id: str
) -> None:
    """Pre-seed the workspace cache so open_pr uses the persisted clone."""
    from pathlib import Path

    from app.ai.agents.code_tools import _WORKSPACE_ATTR

    cache = getattr(service, _WORKSPACE_ATTR, None)
    if cache is None:
        cache = {}
        setattr(service, _WORKSPACE_ATTR, cache)
    cache[("ws", project_id)] = Path(workspace_path)


async def _execute_resumed_tool(
    session: AsyncSession,
    run: AgentRun,
    channel: str,
    tool_name: str,
    tool,
    service: AIService,
    arguments: dict,
    approval_id: uuid.UUID,
    lease: JobLease | None = None,
    before_effect: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Re-run the approved tool and persist the resulting step.

    On a success-classified result the run is completed; on an exception or
    a structured error result it is marked failed with a structured error
    code (ADR-0002 decision 5: approval stays approved).
    """
    from app.execution.checkpoints import execute_checkpointed_tool

    try:
        if lease is not None:
            await lease.ensure_current(session)
        operation_id = uuid.uuid5(run.id, f"approval:{approval_id}")
        previous = await session.scalar(select(AgentRunStep).where(
            AgentRunStep.run_id == run.id, AgentRunStep.operation_id == operation_id,
        ))
        next_index = previous.index if previous is not None else (run.step_count or 0)
        raw_observation = await execute_checkpointed_tool(
            session, run_id=run.id, index=next_index, operation_id=operation_id,
            tool=tool, arguments=arguments, service=service, lease=lease,
            before_effect=before_effect,
        )
        if lease is not None:
            await lease.ensure_current(session, lock=True)
        observation, error_code, failed = _classify_result(tool_name, raw_observation)
        # Persist the truthful local-only marker in the same operation record.
        checkpoint = await session.scalar(select(AgentRunStep).where(
            AgentRunStep.run_id == run.id, AgentRunStep.operation_id == operation_id,
        ))
        if checkpoint is not None:
            checkpoint.observation = redact_execution_text(observation)
        run.step_count = next_index + 1
        if failed:
            run.status = AgentRunStatus.failed.value
            run.error_code = error_code
            run.answer = f"工具 {tool_name} 返回失败结果：{observation}"
        else:
            run.status = AgentRunStatus.completed.value
            run.answer = observation
    except JobLeaseError:
        raise
    except Exception as exc:  # noqa: BLE001
        if lease is not None:
            await lease.ensure_current(session, lock=True)
        classified = classify_exception(exc)
        logger.error(
            "resume: %s failed for run %s (code=%s, type=%s)", tool_name, run.id, classified.code, type(exc).__name__
        )
        run.status = AgentRunStatus.failed.value
        run.error_code = classified.code
        run.answer = redact_execution_text(classified.user_message)
    run.finished_at = datetime.now(UTC).replace(tzinfo=None)


async def _authorize_resume(
    session: AsyncSession, run: AgentRun, approval: ApprovalRequest, approver_id: uuid.UUID,
) -> User:
    """Check current approval and principals, bypassing prior transaction caches."""
    from fastapi import HTTPException
    from app.core.config import get_settings
    from app.core.permissions import ensure_project_permission, invalidate_permission_cache
    from app.models.permission import PermissionAction, PermissionResource

    if (
        approval.status != ApprovalStatus.approved.value
        or approval.entity_type != "custom"
        or approval.entity_id != run.id
        or approval.project_id != run.project_id
        or approval.requester_id != run.user_id
        or run.approval_request_id != approval.id
        or approval.approver_id != approver_id
        or approval.decided_at is None
    ):
        raise AgentError("approval_invalid", "审批尚未批准、已撤销或不再对应当前运行。")
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(
        hours=get_settings().code_agent.approval_window_hours
    )
    created = run.created_at
    if created.tzinfo is not None:
        created = created.astimezone(UTC).replace(tzinfo=None)
    if created < cutoff:
        raise AgentError("approval_expired", "审批恢复窗口已过期，请重新发起运行。")
    user = await session.get(User, approver_id, populate_existing=True)
    if user is None or not user.is_active:
        raise AgentError("approval_invalid", "审批人不存在或已被禁用。")
    invalidate_permission_cache(session)
    try:
        await ensure_project_permission(session, user, run.project_id, PermissionResource.approvals, PermissionAction.approve)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        raise AgentError("approval_invalid", "审批人已无当前项目的审批权限。") from None
    initiator = await session.get(User, run.user_id, populate_existing=True)
    if initiator is None or not initiator.is_active:
        raise AgentError("initiator_missing", "运行发起人不存在或已被禁用。")
    return initiator


async def _approval_manifest_is_current(
    session: AsyncSession, run: AgentRun, approval: ApprovalRequest,
) -> bool:
    """Verify the approved action, inputs, artifacts and current workspace."""
    from app.approvals.manifest import (
        ApprovalManifestError,
        approval_manifest_matches,
        build_approval_manifest,
        manifest_hash_matches,
        workspace_tree_digest,
    )

    manifest = approval.approval_manifest
    if (
        manifest is None
        or not manifest_hash_matches(manifest, approval.approval_manifest_hash)
        or manifest.get("approved_by") != str(approval.approver_id)
        or approval.decided_at is None
        or manifest.get("approved_at") != approval.decided_at.isoformat()
    ):
        return False
    try:
        current = await build_approval_manifest(
            session,
            run,
            approval.payload,
            tree_digest=await workspace_tree_digest(run.workspace_path),
        )
    except (ApprovalManifestError, OSError, ValueError):
        return False
    return approval_manifest_matches(manifest, current)

async def _lock_resume_records(
    session: AsyncSession, run_id: uuid.UUID, approval_id: uuid.UUID
) -> tuple[AgentRun, ApprovalRequest] | None:
    """Lock the run and approval rows, or None when either record is gone."""
    # Serialize duplicate deliveries through the persisted run, including
    # direct callers. A second PostgreSQL session observes the first result
    # after the lock is released and cannot execute the business action again.
    run = await session.scalar(select(AgentRun).where(AgentRun.id == run_id)
                               .with_for_update(of=AgentRun).execution_options(populate_existing=True))
    if run is None:
        logger.warning("resume: agent run %s not found", run_id)
        return None
    approval = await session.scalar(select(ApprovalRequest).where(ApprovalRequest.id == approval_id)
                                    .with_for_update(of=ApprovalRequest).execution_options(populate_existing=True))
    if approval is None:
        logger.warning("resume: approval %s not found", approval_id)
        return None
    return run, approval


async def _resume_skip_state(
    session: AsyncSession, run: AgentRun, run_id: uuid.UUID, approval_id: uuid.UUID
) -> AgentRun | None:
    """Return the run when a resumed step already ran and nothing is pending."""
    interrupted_operation = None
    if run.status == AgentRunStatus.running.value:
        interrupted_operation = await session.scalar(select(AgentRunStep.id).where(
            AgentRunStep.run_id == run.id,
            AgentRunStep.operation_id == uuid.uuid5(run.id, f"approval:{approval_id}"),
        ))
    if run.status != AgentRunStatus.awaiting_approval.value and interrupted_operation is None:
        logger.info(
            "resume: run %s is status=%s, not awaiting_approval; skipping",
            run_id, run.status,
        )
        # Idempotency: a second resume attempt must not repeat the
        # business action already executed by the first one.
        return run
    return None


async def _validate_resume_action(
    session: AsyncSession,
    run: AgentRun,
    approval: ApprovalRequest,
    channel: str,
    *,
    lease: JobLease | None,
) -> tuple[str, Any, dict] | AgentRun:
    """Validate the approved action, or return the run marked failed."""
    tool_name, arguments = _extract_resume_action(approval)
    if tool_name is None or arguments is None:
        await _mark_failed(
            session, run, channel, lease=lease,
            error_code="missing_arguments",
            answer="恢复执行失败：审批记录缺少可恢复的工具参数。",
        )
        return run
    if not await _approval_manifest_is_current(session, run, approval):
        await _mark_failed(
            session, run, channel, lease=lease,
            error_code="approval_binding_mismatch",
            answer="恢复执行失败：批准清单与当前动作、输入或文件树不一致，请重新审批。",
        )
        return run
    tool = get_tool(tool_name)
    if tool is None or tool_name not in RESUMABLE_TOOLS:
        await _mark_failed(
            session, run, channel, lease=lease,
            error_code="unknown_tool",
            answer=f"恢复执行失败：工具 {tool_name} 未登记为可恢复动作。",
        )
        return run
    missing = _missing_required_arguments(tool, arguments)
    if missing:
        await _mark_failed(
            session, run, channel, lease=lease,
            error_code="missing_arguments",
            answer=f"恢复执行失败：{tool_name} 缺少参数 {missing}。",
        )
        return run
    return tool_name, tool, arguments


async def _build_resume_service(
    session: AsyncSession,
    run: AgentRun,
    initiator: User,
    approval: ApprovalRequest,
    tool_name: str,
    lease: JobLease | None,
) -> AIService:
    """Build the tool-calling service for the resumed step.

    The persisted workspace is injected so resume bypasses the in-memory
    cache.
    """
    from app.ai.service import AIService, _get_provider
    from app.ai.providers.base import AIUsageContext

    provider = _get_provider()
    usage_job_id = lease.job_id if lease is not None else None
    usage_attempt_id = None
    if lease is not None:
        from app.models.execution_job import ExecutionAttempt, ExecutionJob

        attempt_number = max(1, await session.scalar(
            select(ExecutionJob.attempt_count).where(ExecutionJob.id == lease.job_id)
        ) or run.attempt)
        usage_attempt_id = await session.scalar(
            select(ExecutionAttempt.id).where(
                ExecutionAttempt.job_id == lease.job_id,
                ExecutionAttempt.attempt == attempt_number,
            )
        )
    # Approval does not lend the approver's wider permissions to the agent.
    service = AIService(
        provider=provider,
        db=session,
        current_user=initiator,
        usage_context=AIUsageContext(
            project_id=run.project_id,
            user_id=initiator.id,
            task_type="agent_resume",
            subject_id=str(run.id),
            run_id=run.id,
            job_id=usage_job_id,
            attempt_id=usage_attempt_id,
            work_item_id=run.work_item_id,
            prompt_version="agent-react.v1",
        ),
    )
    if tool_name == "open_pr":
        approved_tree = (approval.approval_manifest or {}).get("tree_digest")
        if isinstance(approved_tree, str) and approved_tree:
            # The tool repeats this check immediately before creating its local
            # branch, closing the filesystem gap after authorization re-check.
            setattr(service, "_approval_tree_digest", approved_tree)
    return service


async def _resume_attempt(
    session: AsyncSession, run: AgentRun, lease: JobLease | None
) -> int:
    """Attempt number used for the persisted step and the run events."""
    attempt = max(1, run.attempt)
    if lease is None:
        return attempt
    from app.models.execution_job import ExecutionJob

    return max(1, await session.scalar(
        select(ExecutionJob.attempt_count).where(ExecutionJob.id == lease.job_id)
    ) or attempt)


def _resume_binding_is_current(
    current_run: AgentRun,
    current_approval: ApprovalRequest,
    expected_scope: tuple,
    expected_action: str,
) -> bool:
    """Fast, non-IO binding comparison for the pre-effect re-check."""
    return (
        current_run.status == AgentRunStatus.running.value
        and (current_run.project_id, current_run.user_id, current_run.workspace_path,
             current_approval.decided_at) == expected_scope
        and json.dumps(
            _extract_resume_action(current_approval), sort_keys=True, ensure_ascii=False,
        ) == expected_action
    )


def _bundle_is_current(saved_bundle: Any, current_run: AgentRun) -> bool:
    """Whether the fixed context bundle still belongs to the run and initiator."""
    if saved_bundle is None:
        return False
    return (
        saved_bundle.project_id == current_run.project_id
        and saved_bundle.work_item_id == current_run.work_item_id
        and saved_bundle.created_by == current_run.user_id
    )


async def _authorize_resume_effect(
    session: AsyncSession,
    *,
    run: AgentRun,
    approval: ApprovalRequest,
    tool: Any,
    tool_name: str,
    arguments: dict,
    user_id: uuid.UUID,
    service: AIService,
    effect_context_tokens: list,
    expected_scope: tuple,
    expected_action: str,
) -> None:
    """Re-authorize the approved action immediately before its effect.

    Runs inside the guarded tool call, so the approval state is re-checked
    after the intent transaction released its locks. Approval never lends
    the approver wider permissions: the initiator is re-loaded instead.
    """
    from app.core.execution_context import reset_execution_context, set_execution_context
    from app.execution.authorization import (
        authorize_agent_tool, authorize_run_context_read,
        reload_run_initiator, resolve_run_execution_context,
    )

    # Hold these locks through the effect/receipt transaction. Approval
    # may have changed after the intent transaction released its locks.
    current_run = await session.scalar(select(AgentRun).where(AgentRun.id == run.id)
                                       .with_for_update().execution_options(populate_existing=True))
    current_approval = await session.scalar(select(ApprovalRequest).where(ApprovalRequest.id == approval.id)
                                            .with_for_update().execution_options(populate_existing=True))
    if current_run is None or current_approval is None:
        raise AgentError("approval_invalid", "运行或审批记录已不存在。")
    if (
        not _resume_binding_is_current(current_run, current_approval, expected_scope, expected_action)
        or not await _approval_manifest_is_current(session, current_run, current_approval)
    ):
        raise AgentError(
            "approval_binding_mismatch",
            "批准的动作、输入或文件树已变化，请重新审批。",
        )

    service.current_user = await _authorize_resume(
        session, current_run, current_approval, user_id,
    )
    initiator_now = await reload_run_initiator(session, current_run.user_id)
    current_context = await resolve_run_execution_context(
        session, initiator_now, project_id=current_run.project_id,
        authorization_snapshot=current_run.authorization_snapshot,
    )
    effect_token = set_execution_context(current_context)
    effect_context_tokens.append(effect_token)
    try:
        bundle_value = None
        if current_run.context_bundle_id is not None:
            from app.models.agent_run import ContextBundle

            await authorize_run_context_read(
                session, initiator_now, project_id=current_run.project_id,
            )
            saved_bundle = await session.get(ContextBundle, current_run.context_bundle_id)
            if saved_bundle is None or not _bundle_is_current(saved_bundle, current_run):
                raise AgentError(
                    "input_mismatch", "运行固定事项快照不存在或关联不一致。"
                )
            bundle_value = saved_bundle.bundle
        await authorize_agent_tool(
            session, initiator_now, project_id=current_run.project_id,
            bundle=bundle_value, tool=tool, arguments=arguments,
        )
        service.current_user = initiator_now
    except Exception:
        reset_execution_context(effect_token)
        effect_context_tokens.remove(effect_token)
        raise


async def _record_resume_outcome(
    session: AsyncSession,
    run: AgentRun,
    *,
    approval_id: uuid.UUID,
    user_id: uuid.UUID,
    tool_name: str,
    arguments: dict,
    attempt: int,
    lease: JobLease | None,
) -> None:
    """Audit the resumed step and stream its terminal run events."""
    if lease is not None:
        await lease.ensure_current(session, lock=True)
    await AuditService.log_action(
        session,
        user_id=user_id,
        action="agent.run.resume",
        entity_type="agent_run",
        entity_id=str(run.id),
        changes={
            "status": run.status,
            "error_code": run.error_code,
            "approval_id": str(approval_id),
            "tool": tool_name,
        },
    )
    terminal_type = "done" if run.status == AgentRunStatus.completed.value else "error"
    terminal_payload = {"status": run.status}
    if run.error_code:
        terminal_payload["error_code"] = run.error_code
    if run.answer is not None:
        terminal_payload["answer"] = run.answer
    from app.execution.events_stream import append_run_event, commit_and_publish_run_events
    from app.execution.redaction import redact_execution_value

    await append_run_event(
        session, run_id=run.id, type="resumed",
        payload={"approval_id": str(approval_id), "tool": tool_name},
        attempt=attempt,
    )
    await append_run_event(
        session, run_id=run.id, type="step",
        payload={
            "final": True,
            "step": {
                "tool": tool_name,
                "arguments": redact_execution_value(arguments),
                "observation": redact_execution_text(run.answer),
            },
            "status": run.status,
        },
        attempt=attempt,
    )
    await append_run_event(
        session, run_id=run.id, type=terminal_type,
        payload=terminal_payload, attempt=attempt,
    )
    await commit_and_publish_run_events(session)


async def resume_agent_run(
    *,
    run_id: uuid.UUID,
    approval_id: uuid.UUID,
    user_id: uuid.UUID,
    session: AsyncSession | None = None,
    lease: JobLease | None = None,
) -> AgentRun | None:
    """Re-run the paused approved step for an approved agent run."""
    if session is None:
        from app.core.database import async_session
        async with async_session() as owned_session:
            return await resume_agent_run(
                run_id=run_id, approval_id=approval_id, user_id=user_id,
                session=owned_session, lease=lease,
            )
    if lease is not None:
        await lease.ensure_current(session)
    locked = await _lock_resume_records(session, run_id, approval_id)
    if locked is None:
        return None
    run, approval = locked

    channel = str(run.id)

    initiator = await _authorize_resume(session, run, approval, user_id)

    skipped = await _resume_skip_state(session, run, run_id, approval_id)
    if skipped is not None:
        return skipped

    validated = await _validate_resume_action(
        session, run, approval, channel, lease=lease
    )
    if isinstance(validated, AgentRun):
        return validated
    tool_name, tool, arguments = validated

    service = await _build_resume_service(
        session, run, initiator, approval, tool_name, lease
    )

    effect_context_tokens: list = []
    original_service_user = service.current_user
    # Snapshot the approved scope once: the pre-effect re-check must compare
    # against what was authorized here, not against refreshed ORM state.
    expected_scope = (run.project_id, run.user_id, run.workspace_path, approval.decided_at)
    expected_action = json.dumps([tool_name, arguments], sort_keys=True, ensure_ascii=False)

    async def authorize_effect() -> None:
        await _authorize_resume_effect(
            session,
            run=run,
            approval=approval,
            tool=tool,
            tool_name=tool_name,
            arguments=arguments,
            user_id=user_id,
            service=service,
            effect_context_tokens=effect_context_tokens,
            expected_scope=expected_scope,
            expected_action=expected_action,
        )

    if run.workspace_path:
        await _seed_workspace_cache(service, run.workspace_path, str(arguments.get("project_id", "")))

    run.status = AgentRunStatus.running.value
    attempt = await _resume_attempt(session, run, lease)
    try:
        await _execute_resumed_tool(
            session, run, channel, tool_name, tool, service, arguments, approval_id, lease=lease,
            before_effect=authorize_effect,
        )
    finally:
        from app.core.execution_context import reset_execution_context

        for token in reversed(effect_context_tokens):
            reset_execution_context(token)
        service.current_user = original_service_user

    await _record_resume_outcome(
        session,
        run,
        approval_id=approval_id,
        user_id=user_id,
        tool_name=tool_name,
        arguments=arguments,
        attempt=attempt,
        lease=lease,
    )
    return run
