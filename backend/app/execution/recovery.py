"""Worker-interruption recovery and run classification (R13).

When a lease expires without completion, the recovery classifier inspects
the recorded checkpoints to decide the next state:

- ``resumable``: all interrupted tool intents are read-only or idempotent —
  a new attempt may re-execute them.
- ``reconciliation_required``: at least one external-unsafe tool fired with
  an unknown outcome — no new attempt may start until a human verifies it.
- ``interrupted``: the coding session itself died mid-run with no
  recoverable checkpoints; the workspace is PRESERVED for an explicit new
  attempt (never auto-deleted while a live task may reference it).
- ``completed``: the job actually finished before the lease expired — the
  recorded result is reused, never re-run.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.checkpoints import (
    STATUS_INTENT,
    STATUS_STARTED,
    STATUS_NEEDS_VERIFICATION,
    CLASSIFICATION_IDEMPOTENT,
    CLASSIFICATION_DURABLE_CHILD,
    CLASSIFICATION_READ_ONLY,
    CLASSIFICATION_UNSAFE,
    IDEMPOTENT_WRITE_TOOLS,
    READ_ONLY_TOOLS,
    replayable_intent,
    tool_input_hash,
)
from app.models.agent_run import AgentRun, AgentRunStep
from app.models.execution_job import (
    ExecutionAttempt,
    ExecutionJob,
    ExecutionJobStatus,
)
from app.execution.input_identity import agent_input_hash
from app.execution.input_identity import approval_resume_input_hash
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.coding_agent_run import CodingAgentRun
from app.execution.retry import MAX_AUTO_ATTEMPTS, MAX_CUMULATIVE_SECONDS

RECOVERY_RESUMABLE = "resumable"
RECOVERY_RECONCILIATION = "reconciliation_required"
RECOVERY_COMPLETED = "completed"
RECOVERY_INTERRUPTED = "interrupted"


async def _approval_resume_matches(
    db: AsyncSession, job: ExecutionJob, run: AgentRun, payload: dict[str, Any],
) -> bool:
    """Verify an approval-resume job still matches its approved request."""
    approval_id = run.approval_request_id
    approval = await db.get(ApprovalRequest, approval_id) if approval_id else None
    return bool(
        approval is not None
        and approval.status == ApprovalStatus.approved.value
        and approval.entity_type == "custom"
        and approval.entity_id == run.id
        and approval.project_id == run.project_id == job.project_id
        and approval.requester_id == run.user_id
        and approval.approver_id is not None
        and approval.decided_at is not None
        and job.agent_run_id == run.id
        and job.idempotency_key == f"approval_resume:{approval.id}"
        and payload.get("run_id") == str(run.id)
        and payload.get("approval_id") == str(approval.id)
        and payload.get("user_id") == str(approval.approver_id)
        and payload.get("input_hash") == approval_resume_input_hash(run, approval)
    )


def _agent_run_payload_matches(
    job: ExecutionJob, run: AgentRun, payload: dict[str, Any],
) -> bool:
    """Verify the job payload mirrors the persisted agent-run identity."""
    return not (
        job.agent_run_id != run.id or job.project_id != run.project_id
        or payload.get("run_id") != str(run.id)
        or payload.get("project_id") != str(job.project_id)
        or payload.get("user_id") != str(run.user_id)
        or payload.get("goal") != run.goal
        or payload.get("context") != run.context
    )


async def _bundle_identity_hash(
    db: AsyncSession, run: AgentRun, payload: dict[str, Any],
) -> tuple[bool, str | None]:
    """Return whether the saved context bundle matches, plus its recorded hash."""
    authorization_snapshot = run.authorization_snapshot
    if run.context_bundle_id is None:
        if payload.get("context_bundle_id") is not None or payload.get("context_bundle_hash") is not None:
            return False, None
        return True, None
    from app.models.agent_run import ContextBundle

    bundle = await db.get(ContextBundle, run.context_bundle_id)
    if (
        bundle is None or bundle.work_item_id != run.work_item_id
        or bundle.project_id != run.project_id or bundle.created_by != run.user_id
        or payload.get("context_bundle_id") != str(bundle.id)
        or payload.get("context_bundle_hash") != bundle.input_hash
    ):
        return False, None
    bundle_identity = bundle.bundle.get("authorization", {})
    if authorization_snapshot is not None and (
        bundle_identity.get("initiator_user_id") != str(run.user_id)
        or bundle_identity.get("initiator_credential_id")
        != authorization_snapshot.get("api_key_id")
        or bundle_identity.get("scope_projects")
        != authorization_snapshot.get("scope_projects")
        or bundle_identity.get("scope_entities")
        != authorization_snapshot.get("scope_entities")
    ):
        return False, None
    return True, bundle.input_hash


async def _matches_recorded_input(db: AsyncSession, job: ExecutionJob, run: AgentRun) -> bool:
    """Verify the job payload still matches the recorded durable run input."""
    payload = job.payload or {}
    if job.lineage_status != "bound" or run.execution_mode != "durable":
        return False
    if payload.get("kind") == "approval_resume":
        return await _approval_resume_matches(db, job, run, payload)
    if payload.get("kind", "agent_run") != "agent_run":
        return False
    if not _agent_run_payload_matches(job, run, payload):
        return False
    authorization_snapshot = run.authorization_snapshot
    if authorization_snapshot is not None and authorization_snapshot.get(
        "initiator_user_id"
    ) != str(run.user_id):
        return False
    max_steps = payload.get("max_steps")
    if not isinstance(max_steps, int) or isinstance(max_steps, bool):
        return False
    bundle_ok, bundle_hash = await _bundle_identity_hash(db, run, payload)
    if not bundle_ok:
        return False
    expected = agent_input_hash(
        goal=run.goal, context=run.context, max_steps=max_steps,
        project_id=run.project_id, work_item_id=run.work_item_id,
        repository_id=run.repository_id, user_id=run.user_id,
        context_bundle_hash=bundle_hash,
        authorization_snapshot=run.authorization_snapshot,
    )
    return run.input_version == payload.get("input_hash") == expected


async def _matches_coding_input(
    db: AsyncSession, job: ExecutionJob, run: CodingAgentRun,
) -> bool:
    from app.code_agent.service import CodeAgentService
    from app.core.config import get_settings

    payload = job.payload or {}
    if (
        job.action != "coding_run" or job.lineage_status != "bound"
        or job.coding_run_id != run.id or job.project_id != run.project_id
        or run.project_id is None or run.repository_id is None
        or payload.get("kind") != "coding_run"
        or payload.get("coding_run_id") != str(run.id)
        or payload.get("user_id") != str(run.user_id)
    ):
        return False
    authorization_snapshot = run.authorization_snapshot
    if authorization_snapshot is not None and authorization_snapshot.get(
        "initiator_user_id"
    ) != str(run.user_id):
        return False
    bundle_hash = None
    if run.context_bundle_id is not None:
        from app.models.agent_run import ContextBundle

        bundle = await db.get(ContextBundle, run.context_bundle_id)
        if (
            bundle is None or bundle.work_item_id != run.work_item_id
            or bundle.project_id != run.project_id or bundle.created_by != run.user_id
            or payload.get("context_bundle_id") != str(bundle.id)
            or payload.get("context_bundle_hash") != bundle.input_hash
        ):
            return False
        bundle_identity = bundle.bundle.get("authorization", {})
        if authorization_snapshot is not None and (
            bundle_identity.get("initiator_user_id") != str(run.user_id)
            or bundle_identity.get("initiator_credential_id")
            != authorization_snapshot.get("api_key_id")
            or bundle_identity.get("scope_projects")
            != authorization_snapshot.get("scope_projects")
            or bundle_identity.get("scope_entities")
            != authorization_snapshot.get("scope_entities")
        ):
            return False
        bundle_hash = bundle.input_hash
    elif payload.get("context_bundle_id") is not None or payload.get("context_bundle_hash") is not None:
        return False
    expected = CodeAgentService._coding_input_hash(
        repository_id=run.repository_id, project_id=run.project_id,
        user_id=run.user_id, work_item_id=run.work_item_id, prompt=run.prompt,
        agent_name=run.agent_name,
        timeout_seconds=(run.timeout_seconds or get_settings().code_agent.default_timeout_seconds),
        context_bundle_hash=bundle_hash,
        authorization_snapshot=run.authorization_snapshot,
    )
    return payload.get("input_hash") == expected and (
        run.input_version is None or run.input_version == expected
    )


async def _coding_child_replay_receipt(
    db: AsyncSession, parent: AgentRun, step: AgentRunStep,
) -> dict[str, Any] | None:
    """Prove a coding delegate can be replayed through its idempotent outbox."""
    if (step.tool != "drive_coding_agent" or step.operation_id is None
            or not step.arguments_json or not step.input_hash):
        return None
    try:
        arguments = json.loads(step.arguments_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(arguments, dict):
        return None
    expected_hash = tool_input_hash(step.tool, arguments)
    if expected_hash != step.input_hash:
        return None
    key = f"coding_delegate:{parent.id}:{step.operation_id}"
    child_job = await db.scalar(select(ExecutionJob).where(
        ExecutionJob.action == "coding_run", ExecutionJob.idempotency_key == key,
    ))
    if child_job is None:
        return {
            "version": 1, "kind": "coding_run_job", "state": "not_enqueued",
            "input_hash": step.input_hash,
        }
    if child_job.coding_run_id is None or child_job.project_id != parent.project_id:
        return None
    child_run = await db.get(CodingAgentRun, child_job.coding_run_id)
    if (
        child_run is None or child_run.parent_run_id != parent.id
        or not await _matches_coding_input(db, child_job, child_run)
        or child_run.project_id != parent.project_id or child_run.user_id != parent.user_id
        or child_run.prompt != arguments.get("prompt")
        or str(child_run.project_id) != str(arguments.get("project_id"))
        or (arguments.get("agent_name") and child_run.agent_name != arguments.get("agent_name"))
    ):
        return None
    payload = child_job.payload or {}
    if (payload.get("parent_run_id") != str(parent.id)
            or payload.get("operation_id") != str(step.operation_id)):
        return None
    return {
        "version": 1, "kind": "coding_run_job", "state": "enqueued",
        "entity_id": str(child_run.id), "job_id": str(child_job.id),
        "input_hash": step.input_hash,
    }


async def _attempt_time_exhausted(db: AsyncSession, job: ExecutionJob, now) -> bool:
    attempts = (await db.scalars(select(ExecutionAttempt).where(
        ExecutionAttempt.job_id == job.id,
    ))).all()
    elapsed = 0.0
    for attempt in attempts:
        if attempt.started_at is None:
            continue
        start = attempt.started_at if attempt.started_at.tzinfo else attempt.started_at.replace(tzinfo=UTC)
        end = attempt.finished_at or now
        end = end if end.tzinfo else end.replace(tzinfo=UTC)
        elapsed += max((end - start).total_seconds(), 0.0)
    return elapsed >= MAX_CUMULATIVE_SECONDS


def classify_recovery(
    *,
    job_status: str,
    checkpoint_statuses: list[tuple[int, str | None, str | None]],
    live_session_alive: bool = False,
    replayable_write_indices: frozenset[int] = frozenset(),
) -> dict[str, Any]:
    """Classify one expired job from its checkpoint trail (pure function).

    ``checkpoint_statuses`` is [(index, classification, step_status)].
    Never marks an unknown-outcome step as completed.
    """
    if job_status == "succeeded":
        return {
            "recovery": RECOVERY_COMPLETED,
            "action": "reuse_recorded_result",
            "pending_intents": [],
        }

    if live_session_alive:
        return {
            "recovery": RECOVERY_INTERRUPTED,
            "action": "wait_live_worker",
            "pending_intents": [],
        }

    pending = []
    for index, classification, step_status in checkpoint_statuses:
        if step_status in {STATUS_STARTED, STATUS_NEEDS_VERIFICATION}:
            return {
                "recovery": RECOVERY_RECONCILIATION,
                "action": "human_verification",
                "pending_intents": [{"index": index, "reason": "external_outcome_unknown"}],
            }
        if step_status != STATUS_INTENT:
            continue
        if classification == CLASSIFICATION_READ_ONLY or (
            classification in {CLASSIFICATION_IDEMPOTENT, CLASSIFICATION_DURABLE_CHILD}
            and index in replayable_write_indices
        ):
            pending.append({"index": index, "action": "re_execute"})
        else:
            return {
                "recovery": RECOVERY_RECONCILIATION,
                "action": "human_verification",
                "pending_intents": [{"index": index, "reason": "external_outcome_unknown"}],
            }

    if pending:
        return {
            "recovery": RECOVERY_RESUMABLE,
            "action": "start_new_attempt",
            "pending_intents": pending,
        }
    return {
        "recovery": RECOVERY_INTERRUPTED,
        "action": "start_new_attempt",
        "pending_intents": [],
    }


def _valid_system_task(job: ExecutionJob, payload: dict[str, Any]) -> bool:
    """Validate a lineage-free system task payload before replay."""
    if not (
        job.lineage_status == "system"
        and job.agent_run_id is None
        and job.coding_run_id is None
    ):
        return False
    if job.action == "scheduled_task":
        from app.execution.scheduler import validate_scheduled_task_payload

        try:
            validate_scheduled_task_payload(
                project_id=job.project_id,
                payload=payload,
                idempotency_key=job.idempotency_key,
            )
            return True
        except ValueError:
            return False
    if job.action == "project_report_draft":
        from app.reports.draft_jobs import validate_report_draft_payload

        try:
            validate_report_draft_payload(job.project_id, payload)
            return True
        except ValueError:
            return False
    return False


def _system_job_verdict(
    job: ExecutionJob, *, valid_task: bool, live_session_alive: bool,
) -> tuple[dict[str, Any], str | None, str | None, str | None]:
    """Classify an expired system task; return its verdict and settled fields."""
    if live_session_alive:
        return (
            {"recovery": "worker_alive", "action": "reuse_recorded_result", "pending_intents": []},
            None, None, None,
        )
    if not valid_task:
        return (
            {"recovery": "invalid_scheduled_task", "action": "human_verification", "pending_intents": []},
            "failed", "invalid_scheduled_task", "持久后台任务的种类或项目范围无效。",
        )
    if job.cancel_requested:
        return (
            {"recovery": "cancelled", "action": "reuse_recorded_result", "pending_intents": []},
            "cancelled", "cancelled", None,
        )
    if job.attempt_count >= MAX_AUTO_ATTEMPTS:
        return (
            {"recovery": "retry_exhausted", "action": "human_verification", "pending_intents": []},
            "failed", "retry_exhausted", "持久调度任务已达到自动恢复上限。",
        )
    return (
        {"recovery": RECOVERY_RESUMABLE, "action": "start_new_attempt", "pending_intents": []},
        None, None, None,
    )


async def _settle_expired_job(
    db: AsyncSession,
    job: ExecutionJob,
    *,
    now: Any,
    outcome: str,
    error_code: str | None,
    error_detail: str | None,
) -> None:
    """CAS-settle an expired job and its open attempt; never steal a live lease."""
    changed = await db.scalar(update(ExecutionJob).where(
        ExecutionJob.id == job.id,
        ExecutionJob.status.in_(["leased", "running"]),
        ExecutionJob.lease_token == job.lease_token,
        ExecutionJob.lease_expires_at <= now,
    ).values(status=outcome, error_code=error_code, error_detail=error_detail)
      .execution_options(synchronize_session="fetch").returning(ExecutionJob.id))
    if changed is not None:
        await db.execute(update(ExecutionAttempt).where(
            ExecutionAttempt.job_id == job.id,
            ExecutionAttempt.lease_token == job.lease_token,
            ExecutionAttempt.finished_at.is_(None),
        ).values(status=outcome, error_code=error_code, finished_at=now))


async def _reclassify_coding_step(
    db: AsyncSession, run_id: uuid.UUID | None, step: AgentRunStep,
) -> None:
    """Turn an interrupted coding delegate into a durable child when provable."""
    if step.step_status not in {STATUS_STARTED, STATUS_NEEDS_VERIFICATION}:
        return
    if step.tool != "drive_coding_agent":
        return
    parent = await db.get(AgentRun, run_id, populate_existing=True) if run_id else None
    receipt = await _coding_child_replay_receipt(db, parent, step) if parent else None
    if receipt is None:
        return
    step.classification = CLASSIFICATION_DURABLE_CHILD
    step.effect_receipt = receipt
    step.step_status = STATUS_INTENT


def _intent_replay_classification(step: AgentRunStep, proof: bool) -> tuple[str | None, bool]:
    """Return the effective classification for an intent and if it can replay."""
    classification = step.classification
    if classification == CLASSIFICATION_READ_ONLY:
        if step.tool not in READ_ONLY_TOOLS or not proof:
            return CLASSIFICATION_UNSAFE, False
        return classification, False
    if classification == CLASSIFICATION_IDEMPOTENT:
        if step.tool in IDEMPOTENT_WRITE_TOOLS and proof:
            return classification, True
        return CLASSIFICATION_UNSAFE, False
    if classification == CLASSIFICATION_DURABLE_CHILD:
        if proof:
            return classification, True
        return CLASSIFICATION_UNSAFE, False
    return classification, False


def _completed_receipt_valid(step: AgentRunStep, proof: bool) -> bool:
    """Return whether a completed idempotent write has a verifiable receipt."""
    receipt = step.effect_receipt or {}
    return bool(
        proof
        and receipt.get("input_hash") == step.input_hash
        and receipt.get("entity_id")
    )


def _effective_step_status(
    step: AgentRunStep, classification: str | None, proof: bool,
) -> str | None:
    """Downgrade a completed or unrecorded step that cannot be trusted."""
    status = step.step_status
    if status == "completed" and classification == CLASSIFICATION_IDEMPOTENT:
        return status if _completed_receipt_valid(step, proof) else STATUS_NEEDS_VERIFICATION
    if status == "completed" and classification == CLASSIFICATION_DURABLE_CHILD and not proof:
        return STATUS_NEEDS_VERIFICATION
    if status in {"failed", None} and step.tool:
        return STATUS_NEEDS_VERIFICATION
    return status


async def _checkpoint_statuses(
    db: AsyncSession, run_id: uuid.UUID | None, steps: Sequence[AgentRunStep],
) -> tuple[list[tuple[int, str | None, str | None]], set[int]]:
    """Reclassify recorded steps; return their statuses and replayable writes."""
    replayable_writes: set[int] = set()
    checkpoint_statuses: list[tuple[int, str | None, str | None]] = []
    for step in steps:
        await _reclassify_coding_step(db, run_id, step)
        proof = replayable_intent(step)
        classification = step.classification
        if step.step_status == STATUS_INTENT:
            classification, replayable = _intent_replay_classification(step, proof)
            if replayable:
                replayable_writes.add(step.index)
        status = _effective_step_status(step, classification, proof)
        checkpoint_statuses.append((step.index, classification, status))
    return checkpoint_statuses, replayable_writes


async def _settled_run_verdict(
    db: AsyncSession,
    job: ExecutionJob,
    *,
    live_session_alive: bool,
    run_id: uuid.UUID | None,
) -> tuple[dict[str, Any], str | None, str | None, str | None] | None:
    """Reuse a business run that already reached a terminal state."""
    if live_session_alive:
        return None
    if job.coding_run_id:
        coding_run = await db.get(CodingAgentRun, job.coding_run_id, populate_existing=True)
        coding_outcomes = {"completed": "succeeded", "failed": "failed", "cancelled": "cancelled"}
        if coding_run is not None and coding_run.status in coding_outcomes:
            outcome = coding_outcomes[coding_run.status]
            error_code = None if outcome == "succeeded" else "coding_run_failed"
            error_detail = coding_run.error if outcome == "failed" else None
            return (
                {"recovery": RECOVERY_COMPLETED if outcome == "succeeded" else outcome,
                 "action": "reuse_recorded_result", "pending_intents": []},
                outcome, error_code, error_detail,
            )
        return None
    if not run_id:
        return None
    run = await db.get(AgentRun, run_id, populate_existing=True)
    outcomes = {"completed": "succeeded", "awaiting_approval": "awaiting_approval",
                "failed": "failed", "cancelled": "cancelled"}
    if run is None or run.status not in outcomes or (
        run.status == "awaiting_approval" and (job.payload or {}).get("kind") == "approval_resume"
    ):
        return None
    from app.execution.redaction import redact_execution_text

    outcome = outcomes[run.status]
    error_code = run.error_code if outcome == "failed" else None
    error_detail = redact_execution_text(run.answer) if outcome == "failed" else None
    return (
        {"recovery": RECOVERY_COMPLETED if outcome == "succeeded" else outcome,
         "action": "reuse_recorded_result", "pending_intents": []},
        outcome, error_code, error_detail,
    )


async def _new_attempt_verdict(
    db: AsyncSession, job: ExecutionJob, *, now: Any, run_id: uuid.UUID | None,
) -> tuple[dict[str, Any], str | None, str | None, str | None]:
    """Decide whether a fresh attempt may start, or fence the job instead."""
    error_code: str | None = None
    if job.coding_run_id is not None:
        run = await db.get(CodingAgentRun, job.coding_run_id, populate_existing=True)
        if run is None or not await _matches_coding_input(db, job, run):
            error_code = "input_mismatch"
    else:
        run = await db.get(AgentRun, run_id, populate_existing=True) if run_id else None
        if run is None or not await _matches_recorded_input(db, job, run):
            error_code = "input_mismatch"
    if (error_code is None and
            (job.attempt_count >= MAX_AUTO_ATTEMPTS
             or await _attempt_time_exhausted(db, job, now))):
        error_code = "retry_exhausted"
    if error_code is not None:
        return (
            {"recovery": error_code, "action": "human_verification", "pending_intents": []},
            "failed", error_code, None,
        )
    return (
        {"recovery": RECOVERY_RESUMABLE, "action": "start_new_attempt", "pending_intents": []},
        None, None, None,
    )


async def _bound_job_verdict(
    db: AsyncSession,
    job: ExecutionJob,
    *,
    now: Any,
    live_session_alive: bool,
) -> tuple[dict[str, Any], str | None, str | None, str | None]:
    """Classify an expired job that is bound to an agent or coding run."""
    run_id = job.agent_run_id
    steps: Sequence[AgentRunStep] = []
    if run_id:
        steps = (
            await db.execute(
                select(AgentRunStep).where(AgentRunStep.run_id == run_id)
            )
        ).scalars().all()
    checkpoint_statuses, replayable_writes = await _checkpoint_statuses(db, run_id, steps)
    verdict = classify_recovery(
        job_status=job.status,
        checkpoint_statuses=checkpoint_statuses,
        live_session_alive=live_session_alive,
        replayable_write_indices=frozenset(replayable_writes),
    )
    outcome: str | None = None
    error_code: str | None = None
    error_detail: str | None = None
    if verdict["recovery"] == RECOVERY_RECONCILIATION:
        outcome, error_code = "failed", RECOVERY_RECONCILIATION
        error_detail = "外部操作结果未知，需核实回执后再恢复。"
    elif job.cancel_requested and not live_session_alive:
        outcome, error_code = "cancelled", "cancelled"
        verdict = {"recovery": "cancelled", "action": "reuse_recorded_result", "pending_intents": []}
    else:
        settled = await _settled_run_verdict(
            db, job, live_session_alive=live_session_alive, run_id=run_id,
        )
        if settled is not None:
            verdict, outcome, error_code, error_detail = settled
        elif not live_session_alive and verdict["action"] == "start_new_attempt":
            verdict, outcome, error_code, error_detail = await _new_attempt_verdict(
                db, job, now=now, run_id=run_id,
            )
    return verdict, outcome, error_code, error_detail


async def recover_expired_jobs(
    db: AsyncSession,
    *,
    live_session_alive: bool = False,
    job_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """Classify expired work and fence uncertain effects from future claims."""
    from app.execution.jobs import database_now
    now = await database_now(db)
    jobs = (
        await db.execute(
            select(ExecutionJob).where(
                ExecutionJob.id == job_id if job_id is not None else true(),
                ExecutionJob.status.in_(
                    [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
                ),
                ExecutionJob.lease_expires_at.isnot(None),
                ExecutionJob.lease_expires_at <= now,
            ).with_for_update(skip_locked=True)
        )
    ).scalars().all()

    results: list[dict[str, Any]] = []
    for job in jobs:
        if job.action == "scheduled_task" or job.lineage_status == "system":
            payload = job.payload if isinstance(job.payload, dict) else {}
            verdict, outcome, error_code, error_detail = _system_job_verdict(
                job,
                valid_task=_valid_system_task(job, payload),
                live_session_alive=live_session_alive,
            )
        else:
            verdict, outcome, error_code, error_detail = await _bound_job_verdict(
                db, job, now=now, live_session_alive=live_session_alive,
            )
        if outcome is not None:
            # Re-read expiry/token in the mutation guard. A heartbeat or a
            # concurrent recovery must never be overwritten by a stale scan.
            await _settle_expired_job(
                db, job, now=now, outcome=outcome,
                error_code=error_code, error_detail=error_detail,
            )
        results.append({"job_id": str(job.id), **verdict})
    return results


async def requeue_expired_job(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    backoff_seconds: int = 30,
) -> bool:
    """Return an expired job to the pending pool with backoff.

    Refuses when the job is not in an expired lease state, so a live
    worker's job is never stolen.
    """
    from app.execution.jobs import database_now

    verdicts = await recover_expired_jobs(db, job_id=job_id)
    if not verdicts or verdicts[0]["action"] != "start_new_attempt":
        return False
    job = await db.get(ExecutionJob, job_id)
    assert job is not None
    old_token = job.lease_token
    now = await database_now(db)
    result = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.lease_token == old_token,
            or_(
                and_(
                    ExecutionJob.lineage_status == "bound",
                    or_(
                        ExecutionJob.agent_run_id.isnot(None),
                        ExecutionJob.coding_run_id.isnot(None),
                    ),
                ),
                and_(
                    ExecutionJob.lineage_status == "system",
                    ExecutionJob.action.in_(
                        ["scheduled_task", "project_report_draft"]
                    ),
                    ExecutionJob.agent_run_id.is_(None),
                    ExecutionJob.coding_run_id.is_(None),
                ),
            ),
            ExecutionJob.cancel_requested.is_(False),
            ExecutionJob.status.in_(
                [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
            ),
            ExecutionJob.lease_expires_at.isnot(None),
            ExecutionJob.lease_expires_at <= now,
        )
        .values(
            status=ExecutionJobStatus.pending.value,
            lease_owner=None,
            lease_token=None,
            lease_expires_at=None,
            available_at=now + timedelta(seconds=backoff_seconds * 2 ** max(job.attempt_count - 1, 0)),
        )
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    if result.scalar_one_or_none() is None:
        return False
    if job.coding_run_id is not None:
        coding_run = await db.get(CodingAgentRun, job.coding_run_id, populate_existing=True)
        if coding_run is not None:
            coding_run.status = "pending"
            coding_run.error = None
            coding_run.finished_at = None
    await db.execute(update(ExecutionAttempt).where(
        ExecutionAttempt.job_id == job_id, ExecutionAttempt.lease_token == old_token,
        ExecutionAttempt.finished_at.is_(None),
    ).values(status="failed", error_code="lease_expired", finished_at=now))
    return True
