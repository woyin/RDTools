"""Resumable agent step checkpoints (R10).

Before every tool call the runtime persists the normalized tool INTENT; after
the call it records the outcome. Tools are classified so a crash between
intent and result can be resumed safely:

- ``read_only``: re-execution is always safe.
- ``idempotent_write``: DB-only writes covered by the same-transaction
  governance — re-execution after a crash is verifiable and safe to retry.
- ``external_unsafe``: the outcome outside the database is unknown (PR
  created? remote side effect?) — the step is marked needs_verification and
  must NEVER be blindly replayed.

Model (LLM) calls are recorded separately from external tool calls so an
un-persisted model output is never mistaken for an executed step.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import DBAPIError

from app.ai.agents.errors import AgentError
from app.models.agent_run import AgentRun, AgentRunStep
from app.execution.redaction import redact_execution_text, redact_execution_value

if TYPE_CHECKING:
    from app.ai.agents.tools import AgentTool
    from app.ai.service import AIService
    from app.execution.jobs import JobLease

CLASSIFICATION_READ_ONLY = "read_only"
CLASSIFICATION_IDEMPOTENT = "idempotent_write"
CLASSIFICATION_DURABLE_CHILD = "durable_child_job"
CLASSIFICATION_UNSAFE = "external_unsafe"

STATUS_INTENT = "intent_recorded"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_NEEDS_VERIFICATION = "needs_verification"
STATUS_STARTED = "effect_started"


class CheckpointError(AgentError):
    """Execution must stop before another tool can hide a receipt conflict."""

# Tools whose re-execution is safe after a crash.
READ_ONLY_TOOLS = {
    "clarify", "split", "analyze", "decompose", "generate_test_cases",
    "generate_test_plan", "acceptance_checklist", "estimate_effort",
    "detect_risks", "extract_meeting_actions", "detect_duplicates",
    "suggest_assignment", "review_code_change", "link_code",
    "read_file", "list_tree", "list_commits", "get_file_content",
    "suggest_automations",
    "clarify_requirement", "split_requirement", "analyze_requirement", "decompose_requirement",
    "generate_acceptance_checklist", "suggest_automation_rules", "link_code_to_requirements",
    "list_directory", "search_code", "git_log", "git_diff",
    "get_git_status", "get_diff",
}
# DB-only writes: governed use cases make retries verifiable.
IDEMPOTENT_WRITE_TOOLS = {"create_work_item", "create_test_case"}
# Anything touching the outside world with unknown outcomes.
UNSAFE_TOOLS = {
    "open_pr", "drive_coding_agent",
}


def classify_tool(tool_name: str, *, receipt_managed: bool = False) -> str:
    """Conservative classification: unknown tools are external_unsafe."""
    if tool_name in READ_ONLY_TOOLS:
        return CLASSIFICATION_READ_ONLY
    if receipt_managed and tool_name in IDEMPOTENT_WRITE_TOOLS:
        return CLASSIFICATION_IDEMPOTENT
    if tool_name in UNSAFE_TOOLS:
        return CLASSIFICATION_UNSAFE
    return CLASSIFICATION_UNSAFE


def tool_input_hash(tool: str, arguments: dict) -> str:
    normalized = json.dumps(arguments, ensure_ascii=False,
                            sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256((tool + "\n" + normalized).encode()).hexdigest()


def replayable_intent(step: AgentRunStep) -> bool:
    """Require persisted identity and a registered replay-safe tool."""
    if not (step.tool and step.operation_id and step.input_hash and step.arguments_json):
        return False
    try:
        arguments = json.loads(step.arguments_json)
        if not isinstance(arguments, dict) or tool_input_hash(step.tool, arguments) != step.input_hash:
            return False
    except (TypeError, ValueError):
        return False
    return (
        step.classification == CLASSIFICATION_READ_ONLY and step.tool in READ_ONLY_TOOLS
    ) or (
        step.classification == CLASSIFICATION_IDEMPOTENT and step.tool in IDEMPOTENT_WRITE_TOOLS
    ) or (
        step.classification == CLASSIFICATION_DURABLE_CHILD
        and step.tool == "drive_coding_agent"
        and isinstance(step.effect_receipt, dict)
        and step.effect_receipt.get("kind") == "coding_run_job"
        and step.effect_receipt.get("input_hash") == step.input_hash
    )


async def record_tool_intent(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    index: int,
    tool: str,
    arguments_json: str,
    operation_id: uuid.UUID | None = None,
    lease: JobLease | None = None,
    receipt_managed: bool = False,
) -> uuid.UUID:
    """Persist the normalized tool intent BEFORE the call; returns its row id."""
    arguments = json.loads(arguments_json)
    if redact_execution_value(arguments) != arguments:
        raise CheckpointError("unsafe_tool_arguments", "工具参数包含凭据或内部推理，请移除后重试。")
    normalized = json.dumps(arguments, ensure_ascii=False,
                            sort_keys=True, separators=(",", ":"), allow_nan=False)
    input_hash = tool_input_hash(tool, arguments)
    job_id = attempt_id = None
    if lease is not None:
        from app.models.execution_job import ExecutionAttempt, ExecutionJob
        await lease.ensure_current(db, lock=True)
        job = await db.get(ExecutionJob, lease.job_id)
        if job is None or job.agent_run_id != run_id:
            raise CheckpointError("operation_scope_mismatch", "操作不属于当前运行。")
        job_id = job.id
        attempt_id = await db.scalar(select(ExecutionAttempt.id).where(
            ExecutionAttempt.job_id == job.id, ExecutionAttempt.lease_token == lease.token,
        ))
        if attempt_id is None:
            raise CheckpointError("operation_attempt_missing", "操作缺少有效执行尝试。")
    if operation_id is not None:
        # Serialize initial creation. The unique constraint also protects callers
        # that did not use this API; a receipt can never fork for one operation.
        await db.execute(select(AgentRun.id).where(AgentRun.id == run_id).with_for_update())
        existing = await db.scalar(select(AgentRunStep).where(
            AgentRunStep.run_id == run_id, AgentRunStep.operation_id == operation_id,
        ).execution_options(populate_existing=True))
        if existing is not None:
            if existing.input_hash != input_hash or existing.tool != tool or existing.index != index:
                raise CheckpointError("operation_conflict", "相同操作键不能使用不同参数或步骤。")
            return existing.id
    step = AgentRunStep(
        run_id=run_id,
        index=index,
        tool=tool,
        arguments_json=normalized,
        classification=classify_tool(tool, receipt_managed=receipt_managed),
        step_status=STATUS_INTENT,
        operation_id=operation_id,
        input_hash=input_hash if operation_id else None,
        job_id=job_id, attempt_id=attempt_id,
    )
    db.add(step)
    await db.flush()
    return step.id


class _EffectDispatchState:
    """Track whether the external effect was dispatched during one checkpoint."""

    dispatched: bool = False


async def _load_checkpoint_run(
    db: AsyncSession, run_id: uuid.UUID, service: AIService, arguments: dict,
) -> AgentRun:
    """Load the run and verify the actor and project scope of the tool call."""
    run = await db.get(AgentRun, run_id)
    if run is None or service.current_user is None or service.current_user.id != run.user_id:
        raise CheckpointError("operation_actor_mismatch", "操作发起人与运行不一致。")
    if run.project_id and arguments.get("project_id") and str(run.project_id) != arguments["project_id"]:
        raise CheckpointError("operation_scope_mismatch", "操作不属于当前项目。")
    return run


async def _replay_settled_step(db: AsyncSession, step: AgentRunStep) -> str | None:
    """Return the recorded observation of a settled step, or None to execute it."""
    if step.step_status in {STATUS_COMPLETED, STATUS_FAILED}:
        if step.step_status == STATUS_FAILED:
            raise CheckpointError("operation_failed", "该操作已失败，不能自动重放。")
        if step.classification == CLASSIFICATION_IDEMPOTENT and not step.effect_receipt:
            raise CheckpointError("reconciliation_required", "已完成的创建缺少原子回执，需要人工对账。")
        result = step.observation or ""
        await db.commit()
        return result
    if step.step_status in {STATUS_STARTED, STATUS_NEEDS_VERIFICATION}:
        await db.commit()
        raise CheckpointError("reconciliation_required", "外部操作结果未知，需要人工对账。")
    return None


def _classify_observation(
    observation: str, *, require_str: bool,
) -> tuple[bool, dict[str, Any] | None]:
    """Return whether the tool reported an error and its parsed JSON payload.

    Durable child jobs must report valid JSON; a malformed observation is an
    error, not a silent success. Other tools tolerate unparsable output.
    """
    if require_str:
        payload = json.loads(observation) if isinstance(observation, str) else None
    else:
        payload = None
        try:
            payload = json.loads(observation)
        except (ValueError, TypeError):
            pass
    return (isinstance(payload, dict) and "error" in payload), payload


async def _record_effect_attempt(db: AsyncSession, step: AgentRunStep, lease: JobLease | None) -> None:
    """Persist the execution attempt that produced this effect, if leased."""
    if lease is None:
        return
    from app.models.execution_job import ExecutionAttempt

    step.effect_attempt_id = await db.scalar(select(ExecutionAttempt.id).where(
        ExecutionAttempt.job_id == lease.job_id,
        ExecutionAttempt.lease_token == lease.token,
    ))
    if step.effect_attempt_id is None:
        raise CheckpointError("operation_attempt_missing", "结果缺少有效执行尝试。")


async def _verify_creation_receipt(
    db: AsyncSession, step: AgentRunStep, *, tool: AgentTool, run: AgentRun,
    payload: dict[str, Any] | None,
) -> None:
    """Validate and store the atomic receipt of an idempotent create operation."""
    if not isinstance(payload, dict) or payload.get("created") is not True or not payload.get("id"):
        raise CheckpointError("effect_receipt_invalid", "创建操作未返回有效回执。")
    from app.models.work_item import WorkItem
    from app.models.test_case import TestCase

    entity_model = WorkItem if tool.name == "create_work_item" else TestCase
    entity = await db.get(entity_model, uuid.UUID(str(payload["id"])))
    if entity is None or (run.project_id is not None and entity.project_id != run.project_id):
        raise CheckpointError("effect_receipt_invalid", "操作回执没有对应的项目内实体。")
    step.effect_receipt = {
        "version": 1, "entity_type": "work_item" if tool.name == "create_work_item" else "test_case",
        "entity_id": str(payload["id"]), "input_hash": step.input_hash,
    }


async def _record_tool_outcome(
    db: AsyncSession, step: AgentRunStep, *, tool: AgentTool, run: AgentRun,
    lease: JobLease | None, observation: str, require_str_payload: bool,
) -> None:
    """Record the attempt, optional creation receipt, and the tool observation."""
    failed, payload = _classify_observation(observation, require_str=require_str_payload)
    await _record_effect_attempt(db, step, lease)
    if step.classification == CLASSIFICATION_IDEMPOTENT and not failed:
        await _verify_creation_receipt(db, step, tool=tool, run=run, payload=payload)
    await complete_tool_intent(db, step.id, observation=observation,
                               error="tool_error" if failed else None)


async def _dispatch_tool_effect(
    db: AsyncSession, state: _EffectDispatchState, *, tool: AgentTool, arguments: dict,
    service: AIService, run: AgentRun, step: AgentRunStep, lease: JobLease | None,
) -> str:
    """Run the tool effect and persist its outcome inside the caller's fences."""
    from app.ai.agents.tools import call_tool

    if tool.name == "drive_coding_agent":
        state.dispatched = True
        observation = await call_tool(tool, service, arguments)
        if lease is not None:
            await lease.ensure_current(db, lock=True)
        await _record_tool_outcome(
            db, step, tool=tool, run=run, lease=lease, observation=observation,
            require_str_payload=True,
        )
        return observation
    async with db.begin_nested():
        state.dispatched = True
        observation = await call_tool(tool, service, arguments)
        if lease is not None:
            await lease.ensure_current(db, lock=True)
        await _record_tool_outcome(
            db, step, tool=tool, run=run, lease=lease, observation=observation,
            require_str_payload=False,
        )
    return observation


async def _record_effect_failure(
    db: AsyncSession, step: AgentRunStep, lease: JobLease | None, exc: Exception,
    *, dispatched: bool,
) -> bool:
    """Persist the failure state; return True when the caller must re-raise it."""
    from app.execution.jobs import JobLeaseError

    if isinstance(exc, JobLeaseError):
        return True
    if lease is not None:
        await lease.ensure_current(db, lock=True)
    await db.refresh(step)
    step.step_status = (STATUS_NEEDS_VERIFICATION if dispatched and step.classification == CLASSIFICATION_UNSAFE
                        else STATUS_FAILED)
    step.error = type(exc).__name__
    await db.commit()
    return False


async def _prepare_checkpoint_step(
    db: AsyncSession, checkpoint_id: uuid.UUID, *, lease: JobLease | None,
) -> tuple[AgentRunStep, str | None]:
    """Lock the intent row and return its settled observation when it is final."""
    step = await db.scalar(select(AgentRunStep).where(AgentRunStep.id == checkpoint_id)
                           .with_for_update().execution_options(populate_existing=True))
    assert step is not None
    if lease is not None:
        await lease.ensure_current(db)
    settled = await _replay_settled_step(db, step)
    if settled is not None:
        return step, settled
    if step.classification == CLASSIFICATION_UNSAFE:
        step.step_status = STATUS_STARTED
        await db.commit()  # A crash from this point may have an external effect.
    if lease is not None:
        await lease.ensure_current(db, lock=step.classification == CLASSIFICATION_IDEMPOTENT)
    return step, None


async def execute_checkpointed_tool(
    db: AsyncSession, *, run_id: uuid.UUID, index: int, tool: AgentTool,
    arguments: dict, service: AIService, operation_id: uuid.UUID | None = None,
    lease: JobLease | None = None,
    before_effect: Callable[[], Awaitable[None]] | None = None,
) -> str:
    """Commit intent first; commit DB creation and its receipt atomically.

    Completed operations reuse the recorded observation. Unknown external
    outcomes remain fenced for reconciliation; no automatic second write.
    Callers own run/approval authorization; this boundary verifies actor/scope.
    """
    run = await _load_checkpoint_run(db, run_id, service, arguments)
    operation_id = operation_id or uuid.uuid5(run_id, f"step:{index}")
    checkpoint_id = await record_tool_intent(
        db, run_id=run_id, index=index, tool=tool.name,
        arguments_json=json.dumps(arguments, ensure_ascii=False), operation_id=operation_id,
        lease=lease, receipt_managed=True,
    )
    await db.commit()
    step, settled = await _prepare_checkpoint_step(db, checkpoint_id, lease=lease)
    if settled is not None:
        return settled
    dispatch_state = _EffectDispatchState()
    try:
        # Intent/start commits release authorization locks. Reacquire and
        # validate them in the effect transaction, not in the earlier one.
        if before_effect is not None:
            await before_effect()
        if lease is not None:
            await lease.ensure_current(db)
        observation = await _dispatch_tool_effect(
            db, dispatch_state, tool=tool, arguments=arguments, service=service,
            run=run, step=step, lease=lease,
        )
    except DBAPIError:
        # A database/connection fault is not a tool verdict. The savepoint
        # rolls back local effects; the previously committed intent survives.
        raise
    except Exception as exc:
        if await _record_effect_failure(
            db, step, lease, exc, dispatched=dispatch_state.dispatched
        ):
            raise
        if isinstance(exc, AgentError):
            raise CheckpointError(exc.code, redact_execution_text(exc.user_message) or "工具执行失败") from None
        raise RuntimeError(f"工具执行失败（{type(exc).__name__}）") from None
    await db.commit()
    return redact_execution_text(observation) or ""


async def complete_tool_intent(
    db: AsyncSession,
    checkpoint_id: uuid.UUID,
    *,
    observation: str | None,
    error: str | None,
) -> None:
    """Record the outcome for a previously persisted intent."""
    step = await db.get(AgentRunStep, checkpoint_id)
    if step is None:
        return
    step.observation = redact_execution_text(observation)
    step.error = redact_execution_text(error)
    step.step_status = STATUS_FAILED if error else STATUS_COMPLETED
    await db.flush()


async def mark_needs_verification(
    db: AsyncSession,
    checkpoint_id: uuid.UUID,
    *,
    note: str,
) -> None:
    """Flag an intent whose external outcome is unknown — never replay it."""
    step = await db.get(AgentRunStep, checkpoint_id)
    if step is None:
        return
    step.step_status = STATUS_NEEDS_VERIFICATION
    step.error = redact_execution_text(note)
    await db.flush()


async def plan_resume(db: AsyncSession, run_id: uuid.UUID) -> dict:
    """Build the resumption plan for an interrupted run.

    Returns, per recorded step: skip (completed), re_execute (safe
    classification, outcome missing), or needs_verification (external-unsafe
    without a recorded outcome). Model-internal state is NOT claimed
    recoverable: the plan restarts the LLM dialogue with completed evidence
    replayed from the transcript.
    """
    steps = (
        await db.execute(
            select(AgentRunStep)
            .where(AgentRunStep.run_id == run_id)
            .order_by(AgentRunStep.index.asc())
        )
    ).scalars().all()

    actions = []
    for step in steps:
        if step.step_status in (STATUS_COMPLETED, STATUS_FAILED,
                                STATUS_NEEDS_VERIFICATION, STATUS_STARTED):
            verified_write = (
                step.classification not in {CLASSIFICATION_IDEMPOTENT, CLASSIFICATION_DURABLE_CHILD}
                or (replayable_intent(step)
                    and isinstance(step.effect_receipt, dict)
                    and step.effect_receipt.get("input_hash") == step.input_hash
                    and (step.classification == CLASSIFICATION_DURABLE_CHILD
                         or bool(step.effect_receipt.get("entity_id"))))
            )
            actions.append({
                "index": step.index,
                "tool": step.tool,
                "action": "skip" if step.step_status == STATUS_COMPLETED and verified_write
                          else "needs_verification",
            })
        elif step.step_status == STATUS_INTENT:
            if replayable_intent(step):
                actions.append({"index": step.index, "tool": step.tool, "action": "re_execute"})
            else:
                actions.append({"index": step.index, "tool": step.tool, "action": "needs_verification"})
        else:
            # A fully recorded step has no intent status (legacy rows): skip.
            actions.append({"index": step.index, "tool": step.tool, "action": "skip"})

    resume_index = max((a["index"] for a in actions), default=-1) + 1
    return {
        "resume_index": resume_index,
        "actions": actions,
    }
