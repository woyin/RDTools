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
    conditions = [
        ExecutionJob.lineage_status == "bound",
        or_(
            ExecutionJob.status == ExecutionJobStatus.pending.value,
            # Recovery policy: a job whose lease expired is claimable again.
            and_(
                ExecutionJob.status.in_(
                    [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
                ),
                ExecutionJob.lease_expires_at.isnot(None),
                ExecutionJob.lease_expires_at <= now,
            ),
        ),
        ExecutionJob.available_at <= now,
    ]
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
            ExecutionJob.lineage_status == "bound",
            or_(
                ExecutionJob.status == ExecutionJobStatus.pending.value,
                and_(
                    ExecutionJob.status.in_(
                        [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
                    ),
                    ExecutionJob.lease_expires_at.isnot(None),
                    ExecutionJob.lease_expires_at <= now,
                ),
            ),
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
    return await db.get(ExecutionJob, candidate)


async def heartbeat(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    worker_id: str,
    extend_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Extend the lease; token-fenced. Returns False when the lease is lost."""
    now = await database_now(db)
    result = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.lease_token == lease_token,
            ExecutionJob.lease_owner == worker_id,
            ExecutionJob.lease_expires_at > now,
            ExecutionJob.cancel_requested.is_(False),
            ExecutionJob.status.in_(
                [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
            ),
        )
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
    result = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.lease_token == lease_token,
            ExecutionJob.lease_owner == worker_id,
            ExecutionJob.lease_expires_at > now,
            ExecutionJob.status.in_(
                [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
            ),
        )
        .values(
            status=status_value,
            error_code=error_code,
            error_detail=error_detail,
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


async def request_cancel(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    run_event: bool = True,
) -> bool:
    """Cooperative cancellation: flag the job; the lease holder polls it.

    Idempotent: repeated requests return True without side effects. Pending
    jobs are cancelled outright (they never start); leased/running jobs get
    the flag and the worker stops them between steps. A durable run event
    records the request.
    """
    from app.execution.events_stream import append_run_event

    now = await database_now(db)
    # Cancel outright if still pending: never starts.
    pending = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.status == ExecutionJobStatus.pending.value,
        )
        .values(
            status=ExecutionJobStatus.cancelled.value,
            cancel_requested=True,
            finished_cancel=now,
        )
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    if pending.scalar_one_or_none() is not None:
        if run_event:
            await append_run_event(
                db, run_id=job_id, type="cancelled",
                payload={"phase": "pending"},
            )
        await db.flush()
        return True

    # Running: flag for the lease holder to observe.
    # Already cancelled: idempotent success.
    already = await db.get(ExecutionJob, job_id)
    if already is not None and already.status == ExecutionJobStatus.cancelled.value:
        return True

    running = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.status.in_(
                [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
            ),
        )
        .values(cancel_requested=True)
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    cancelled = running.scalar_one_or_none() is not None
    if cancelled and run_event:
        await append_run_event(
            db, run_id=job_id, type="cancel_requested",
            payload={"phase": "running"},
        )
        await db.flush()
    return cancelled
