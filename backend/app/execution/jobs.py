"""Job claiming, heartbeats, and fenced completion (R09).

Workers claim due jobs through atomic database updates (PostgreSQL uses
``FOR UPDATE SKIP LOCKED`` so two workers can never hold the same lease).
Every claim issues an unreusable lease token; heartbeats, completion, and
failure MUST present that token — a worker that lost its lease (expired and
re-claimed, per the recovery policy) cannot overwrite the new owner's
result. SQLite is explicitly limited to a single worker: the claim guard
still works, but SKIP LOCKED concurrency is a PostgreSQL capability.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution_job import (
    ExecutionAttempt,
    ExecutionJob,
    ExecutionJobAction,
    ExecutionJobStatus,
)

DEFAULT_LEASE_SECONDS = 120
DEFAULT_MAX_CONCURRENT_PER_WORKER = 4

# Actions that run as durable system jobs without a bound run row.
# JR-AI08 added project_report_draft to this family.
SYSTEM_JOB_ACTIONS = (
    ExecutionJobAction.scheduled_task.value,
    ExecutionJobAction.project_report_draft.value,
)


def _system_job_condition():
    return or_(
        *(
            and_(
                ExecutionJob.action == action,
                ExecutionJob.lineage_status == "system",
            )
            for action in SYSTEM_JOB_ACTIONS
        )
    )


class CancellationOutcome(StrEnum):
    """The durable state reached by a cancellation request."""

    cancel_requested = "cancel_requested"
    cancelled = "cancelled"
    already_terminal = "already_terminal"
    not_found = "not_found"


class JobLeaseError(RuntimeError):
    """A fenced operation failed because the caller no longer holds the lease."""

    def __init__(self, job_id: uuid.UUID, message: str):
        self.job_id = job_id
        super().__init__(message)


@dataclass(frozen=True)
class JobLease:
    """Authority for one attempt, checked again at each persistence boundary."""

    job_id: uuid.UUID
    token: uuid.UUID
    worker_id: str

    async def ensure_current(self, db: AsyncSession, *, lock: bool = False) -> None:
        # Never flush a pending stale result before acquiring its write fence.
        with db.no_autoflush:
            statement = select(
                ExecutionJob.lease_token, ExecutionJob.lease_owner,
                ExecutionJob.lease_expires_at, ExecutionJob.status,
                ExecutionJob.cancel_requested,
            ).where(ExecutionJob.id == self.job_id)
            if lock:
                statement = statement.with_for_update(of=ExecutionJob)
            row = (await db.execute(statement)).one_or_none()
            now = await database_now(db)
        expiry = row.lease_expires_at if row is not None else None
        if expiry is not None and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if (
            row is None or row.lease_token != self.token
            or row.lease_owner != self.worker_id
            or row.status not in {"leased", "running"}
            or row.cancel_requested or expiry is None or expiry <= now
        ):
            raise JobLeaseError(self.job_id, "execution no longer owns a live lease")


async def database_now(db: AsyncSession) -> datetime:
    """Use the queue database's clock for due times and lease timestamps.

    PostgreSQL defaults available_at on the database host. Comparing it to
    a worker clock can delay a due job or prematurely expire a lease. SQLite
    is embedded on the single worker host and uses that host's UTC clock.
    """
    if _supports_skip_locked(db):
        value = await db.scalar(select(func.clock_timestamp()))
        if value is None:
            raise RuntimeError("database clock is unavailable")
        return value
    return datetime.now(UTC)


def _supports_skip_locked(db: AsyncSession) -> bool:
    bind = db.get_bind()
    return bind is not None and getattr(bind.dialect, "name", "") == "postgresql"


async def _active_leases_for_worker(db: AsyncSession, worker_id: str) -> int:
    total = await db.scalar(
        select(func.count())
        .select_from(ExecutionJob)
        .where(
            ExecutionJob.lease_owner == worker_id,
            ExecutionJob.status.in_(
                [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
            ),
        )
    )
    return int(total or 0)


async def claim_due_job(
    db: AsyncSession,
    *,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    action: ExecutionJobAction | None = None,
    job_id: uuid.UUID | None = None,
    max_concurrent: int = DEFAULT_MAX_CONCURRENT_PER_WORKER,
) -> ExecutionJob | None:
    """Atomically claim one due job for ``worker_id``.

    The claim is a single guarded UPDATE over the oldest claimable pending
    job; PostgreSQL's SKIP LOCKED keeps concurrent workers from selecting
    the same row. Returns None when nothing is claimable or the worker is
    already at its concurrency cap.
    """
    active = await _active_leases_for_worker(db, worker_id)
    if active >= max_concurrent:
        return None

    now = await database_now(db)
    system_condition = _system_job_condition()
    conditions = [
        or_(ExecutionJob.lineage_status == "bound", system_condition),
        # Expired work must first cross the recovery classifier. An expired
        # lease by itself says nothing about whether its effects are replayable.
        ExecutionJob.status == ExecutionJobStatus.pending.value,
        ExecutionJob.cancel_requested.is_(False),
        ExecutionJob.available_at <= now,
    ]
    if job_id is not None:
        conditions.append(ExecutionJob.id == job_id)
    if action is not None:
        conditions.append(ExecutionJob.action == action.value)

    candidate_stmt = (
        select(ExecutionJob.id)
        .where(*conditions)
        .order_by(ExecutionJob.available_at.asc(), ExecutionJob.id.asc())
        .limit(1)
    )
    if _supports_skip_locked(db):
        candidate_stmt = candidate_stmt.with_for_update(skip_locked=True)
    candidate = (await db.execute(candidate_stmt)).scalar_one_or_none()
    if candidate is None:
        return None

    lease_token = uuid.uuid4()
    claim = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == candidate,
            or_(ExecutionJob.lineage_status == "bound", _system_job_condition()),
            ExecutionJob.status == ExecutionJobStatus.pending.value,
            ExecutionJob.cancel_requested.is_(False),
        )
        .values(
            status=ExecutionJobStatus.leased.value,
            lease_owner=worker_id,
            lease_token=lease_token,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
            attempt_count=ExecutionJob.attempt_count + 1,
        )
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id, ExecutionJob.attempt_count)
    )
    row = claim.first()
    if row is None:
        return None  # another worker won the row
    attempt_number = row.attempt_count

    attempt = ExecutionAttempt(
        job_id=candidate,
        attempt=attempt_number,
        lease_token=lease_token,
        lease_owner=worker_id,
        status=ExecutionJobStatus.leased.value,
        started_at=now,
    )
    db.add(attempt)
    await db.flush()
    return await db.get(ExecutionJob, candidate, populate_existing=True)


async def heartbeat(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    worker_id: str,
    extend_seconds: int = DEFAULT_LEASE_SECONDS,
    allow_cancel_requested: bool = False,
) -> bool:
    """Extend the lease; token-fenced. Returns False when the lease is lost."""
    now = await database_now(db)
    conditions = [
        ExecutionJob.id == job_id,
        ExecutionJob.lease_token == lease_token,
        ExecutionJob.lease_owner == worker_id,
        ExecutionJob.lease_expires_at > now,
        ExecutionJob.status.in_(
            [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
        ),
    ]
    if not allow_cancel_requested:
        conditions.append(ExecutionJob.cancel_requested.is_(False))
    result = await db.execute(
        update(ExecutionJob)
        .where(*conditions)
        .values(lease_expires_at=now + timedelta(seconds=extend_seconds))
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    return result.scalar_one_or_none() is not None


async def mark_running(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
) -> None:
    """Fenced pending/leased -> running transition."""
    now = await database_now(db)
    result = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.lease_token == lease_token,
            ExecutionJob.lease_expires_at > now,
            ExecutionJob.cancel_requested.is_(False),
            ExecutionJob.status.in_(
                [ExecutionJobStatus.pending.value, ExecutionJobStatus.leased.value]
            ),
        )
        .values(status=ExecutionJobStatus.running.value)
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    if result.scalar_one_or_none() is None:
        raise JobLeaseError(job_id, "lease lost before running")


async def complete_job(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    worker_id: str,
    succeeded: bool | None = None,
    outcome: ExecutionJobStatus | None = None,
    error_code: str | None = None,
    error_detail: str | None = None,
    allow_cancel_requested: bool = False,
) -> None:
    """Fenced completion: a stale worker cannot overwrite the new result."""
    now = await database_now(db)
    if outcome is None:
        if succeeded is None:
            raise ValueError("job completion requires an outcome")
        outcome = ExecutionJobStatus.succeeded if succeeded else ExecutionJobStatus.failed
    elif succeeded is not None:
        raise ValueError("specify outcome or succeeded, not both")
    if outcome not in {
        ExecutionJobStatus.succeeded, ExecutionJobStatus.failed,
        ExecutionJobStatus.cancelled, ExecutionJobStatus.awaiting_approval,
    }:
        raise ValueError("invalid job completion outcome")
    status_value = outcome.value
    conditions = [
        ExecutionJob.id == job_id,
        ExecutionJob.lease_token == lease_token,
        ExecutionJob.lease_owner == worker_id,
        ExecutionJob.lease_expires_at > now,
        ExecutionJob.status.in_(
            [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
        ),
    ]
    if not allow_cancel_requested:
        conditions.append(ExecutionJob.cancel_requested.is_(False))
    result = await db.execute(
        update(ExecutionJob)
        .where(*conditions)
        .values(
            status=status_value,
            error_code=error_code,
            error_detail=error_detail,
            finished_cancel=now if outcome == ExecutionJobStatus.cancelled else None,
        )
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    if result.scalar_one_or_none() is None:
        raise JobLeaseError(job_id, "lease lost: another worker owns this job")

    # Close the attempt history row that matches this lease token.
    await db.execute(
        update(ExecutionAttempt)
        .where(
            ExecutionAttempt.job_id == job_id,
            ExecutionAttempt.lease_token == lease_token,
        )
        .values(
            status=status_value,
            error_code=error_code,
            error_detail=error_detail,
            finished_at=now,
        )
    )
    await db.flush()


async def _cancel_unclaimed_job(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    now: datetime,
    run_id: uuid.UUID,
    attempt: int,
    run_event: bool,
) -> CancellationOutcome | None:
    """Cancel a job that no worker owns, or return None if a lease took it."""
    from app.execution.events_stream import append_run_event

    immediate = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.status.in_([
                ExecutionJobStatus.pending.value,
                ExecutionJobStatus.awaiting_approval.value,
            ]),
        )
        .values(
            status=ExecutionJobStatus.cancelled.value,
            cancel_requested=True,
            finished_cancel=now,
        )
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    if immediate.scalar_one_or_none() is None:
        return None
    if run_event:
        await append_run_event(
            db, run_id=run_id, type="cancelled",
            payload={"phase": "before_execution"}, attempt=max(1, attempt),
        )
    await db.flush()
    return CancellationOutcome.cancelled


async def _mark_leased_job_cancel_requested(
    db: AsyncSession,
    job: ExecutionJob,
    *,
    run_id: uuid.UUID,
    attempt: int,
    run_event: bool,
) -> CancellationOutcome | None:
    """Flag a leased/running job so its worker stops the real process.

    Returns None when the CAS lost the race, so the caller re-reads the row.
    """
    from app.execution.events_stream import append_run_event

    if job.cancel_requested:
        return CancellationOutcome.cancel_requested
    running = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job.id,
            ExecutionJob.status.in_([
                ExecutionJobStatus.leased.value,
                ExecutionJobStatus.running.value,
            ]),
            ExecutionJob.cancel_requested.is_(False),
        )
        .values(cancel_requested=True)
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    if running.scalar_one_or_none() is not None:
        if run_event:
            await append_run_event(
                db, run_id=run_id, type="cancel_requested",
                payload={"phase": "running"}, attempt=max(1, attempt),
            )
        await db.flush()
        return CancellationOutcome.cancel_requested
    return None


async def request_cancel(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    run_id: uuid.UUID | None = None,
    attempt: int = 1,
    run_event: bool = True,
) -> CancellationOutcome:
    """Cancel an unclaimed job or request cancellation from its lease holder.

    Pending and approval-waiting jobs are cancelled immediately because no
    process owns them. Leased/running jobs retain their status until the
    worker confirms that the actual process has stopped.
    """
    run_id = run_id or job_id
    now = await database_now(db)
    job = await db.get(ExecutionJob, job_id, populate_existing=True)
    if job is None:
        return CancellationOutcome.not_found

    if job.status in {
        ExecutionJobStatus.pending.value,
        ExecutionJobStatus.awaiting_approval.value,
    }:
        # Cancel outright only if no lease holder owns process cleanup.
        outcome = await _cancel_unclaimed_job(
            db, job_id, now=now, run_id=run_id, attempt=attempt, run_event=run_event,
        )
        if outcome is not None:
            return outcome
        job = await db.get(ExecutionJob, job_id, populate_existing=True)
        if job is None:
            return CancellationOutcome.not_found

    if job.status in {
        ExecutionJobStatus.leased.value,
        ExecutionJobStatus.running.value,
    }:
        outcome = await _mark_leased_job_cancel_requested(
            db, job, run_id=run_id, attempt=attempt, run_event=run_event,
        )
        if outcome is not None:
            return outcome

    current = await db.get(ExecutionJob, job_id, populate_existing=True)
    if current is None:
        return CancellationOutcome.not_found
    if current.status == ExecutionJobStatus.cancelled.value:
        return CancellationOutcome.cancelled
    if current.status in {
        ExecutionJobStatus.leased.value,
        ExecutionJobStatus.running.value,
    } and current.cancel_requested:
        return CancellationOutcome.cancel_requested
    return CancellationOutcome.already_terminal


async def request_run_cancel(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    action: ExecutionJobAction,
) -> CancellationOutcome:
    """Resolve a business run to its distinct job ID, then cancel that job.

    Cancelling an AgentRun also asks all active delegated coding jobs to stop.
    Each child becomes ``cancelled`` only when its own worker confirms stop.
    """
    from app.models.coding_agent_run import CodingAgentRun

    run_fk = (
        ExecutionJob.agent_run_id
        if action == ExecutionJobAction.agent_run
        else ExecutionJob.coding_run_id
    )
    job = await db.scalar(
        select(ExecutionJob)
        .where(ExecutionJob.action == action.value, run_fk == run_id)
        .order_by(ExecutionJob.created_at.desc())
        .limit(1)
    )
    if job is None:
        return CancellationOutcome.not_found
    outcome = await request_cancel(
        db, job.id, run_id=run_id, attempt=max(1, job.attempt_count),
    )
    if outcome == CancellationOutcome.cancelled:
        await _finish_unstarted_run_cancel(db, run_id=run_id, action=action)
    if action == ExecutionJobAction.agent_run and outcome in {
        CancellationOutcome.cancel_requested, CancellationOutcome.cancelled,
    }:
        children = (await db.execute(
            select(ExecutionJob.id, CodingAgentRun.id, ExecutionJob.attempt_count)
            .join(CodingAgentRun, CodingAgentRun.id == ExecutionJob.coding_run_id)
            .where(
                CodingAgentRun.parent_run_id == run_id,
                ExecutionJob.action == ExecutionJobAction.coding_run.value,
                ExecutionJob.status.in_([
                    ExecutionJobStatus.pending.value,
                    ExecutionJobStatus.leased.value,
                    ExecutionJobStatus.running.value,
                    ExecutionJobStatus.awaiting_approval.value,
                ]),
            )
        )).all()
        for child_job_id, child_run_id, child_attempt in children:
            child_outcome = await request_cancel(
                db, child_job_id, run_id=child_run_id,
                attempt=max(1, child_attempt),
            )
            if child_outcome == CancellationOutcome.cancelled:
                await _finish_unstarted_run_cancel(
                    db, run_id=child_run_id, action=ExecutionJobAction.coding_run,
                )
    return outcome


async def _finish_unstarted_run_cancel(
    db: AsyncSession, *, run_id: uuid.UUID, action: ExecutionJobAction,
) -> None:
    """Keep the business run terminal state aligned with an unclaimed job."""
    now = (await database_now(db)).replace(tzinfo=None)
    if action == ExecutionJobAction.agent_run:
        from app.models.agent_run import AgentRun

        run = await db.get(AgentRun, run_id, populate_existing=True)
        if run is not None and run.status not in {"completed", "cancelled"}:
            run.status = "cancelled"
            run.finished_at = now
        return

    from app.models.coding_agent_run import CodingAgentRun

    run = await db.get(CodingAgentRun, run_id, populate_existing=True)
    if run is not None and run.status not in {"completed", "cancelled"}:
        run.status = "cancelled"
        run.finished_at = now
