"""Recovery classification tests (R13)."""

import uuid
from datetime import datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.checkpoints import (
    STATUS_COMPLETED,
    STATUS_INTENT,
    record_tool_intent,
)
from app.execution.recovery import (
    RECOVERY_COMPLETED,
    RECOVERY_INTERRUPTED,
    RECOVERY_RECONCILIATION,
    RECOVERY_RESUMABLE,
    classify_recovery,
    recover_expired_jobs,
    requeue_expired_job,
)
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.execution_job import (
    ExecutionJob,
    ExecutionJobAction,
    ExecutionJobStatus,
)


def _ck(index, classification, status):
    return (index, classification, status)


def test_completed_job_reuses_result():
    verdict = classify_recovery(
        job_status="succeeded",
        checkpoint_statuses=[_ck(0, "read_only", STATUS_COMPLETED)],
    )
    assert verdict["recovery"] == RECOVERY_COMPLETED
    assert verdict["action"] == "reuse_recorded_result"


def test_unknown_external_outcome_requires_reconciliation():
    """open_pr 意图已持久化但结果未知：转 reconciliation，绝不标 completed。"""
    verdict = classify_recovery(
        job_status="running",
        checkpoint_statuses=[
            _ck(0, "read_only", STATUS_COMPLETED),
            _ck(1, "external_unsafe", STATUS_INTENT),
        ],
    )
    assert verdict["recovery"] == RECOVERY_RECONCILIATION
    assert verdict["pending_intents"][0]["reason"] == "external_outcome_unknown"


def test_safe_pending_intents_are_resumable():
    verdict = classify_recovery(
        job_status="leased",
        checkpoint_statuses=[
            _ck(0, "read_only", STATUS_INTENT),
            _ck(1, "idempotent_write", STATUS_INTENT),
        ],
    )
    assert verdict["recovery"] == RECOVERY_RESUMABLE
    assert verdict["action"] == "start_new_attempt"
    assert len(verdict["pending_intents"]) == 2


def test_no_checkpoints_means_interrupted():
    verdict = classify_recovery(job_status="running", checkpoint_statuses=[])
    assert verdict["recovery"] == RECOVERY_INTERRUPTED
    assert verdict["action"] == "start_new_attempt"


def test_live_session_blocks_new_attempt():
    verdict = classify_recovery(
        job_status="running",
        checkpoint_statuses=[_ck(0, "read_only", STATUS_INTENT)],
        live_session_alive=True,
    )
    assert verdict["recovery"] == RECOVERY_INTERRUPTED
    assert verdict["action"] == "wait_live_worker"


async def _seed_expired_job(db: AsyncSession, with_checkpoints: bool = True):
    from app.models.project import Project
    from app.models.user import User

    owner = User(
        username=f"rec-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"REC-{uuid.uuid4().hex[:6]}",
        key=f"RC{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    job = ExecutionJob(
        project_id=project.id,
        action=ExecutionJobAction.agent_run.value,
        payload={},
        status=ExecutionJobStatus.running.value,
        lease_owner="dead-worker",
        lease_expires_at=datetime(2020, 1, 1),  # long expired (naive = DB clock)
        attempt_count=1,
    )
    db.add(job)
    await db.flush()
    run = None
    if with_checkpoints:
        run = AgentRun(
            project_id=project.id, user_id=owner.id, goal="g",
            status=AgentRunStatus.running.value,
        )
        db.add(run)
        await db.flush()
        await record_tool_intent(
            db, run_id=run.id, index=0, tool="open_pr", arguments_json="{}"
        )
    if run is not None:
        job.payload = {"run_id": str(run.id)}
        await db.flush()
    return job


@pytest.mark.asyncio
async def test_recover_scan_flags_reconciliation(db_session):
    job = await _seed_expired_job(db_session, with_checkpoints=True)
    await db_session.commit()

    results = await recover_expired_jobs(db_session)
    match = next(r for r in results if r["job_id"] == str(job.id))
    assert match["recovery"] == RECOVERY_RECONCILIATION


@pytest.mark.asyncio
async def test_requeue_only_touches_expired_jobs(db_session):
    job = await _seed_expired_job(db_session, with_checkpoints=False)
    await db_session.commit()

    assert await requeue_expired_job(db_session, job_id=job.id) is True
    await db_session.commit()
    row = await db_session.get(ExecutionJob, job.id)
    assert row.status == ExecutionJobStatus.pending.value
    assert row.lease_token is None

    # A non-expired leased job is never stolen.
    import datetime as dt

    live = ExecutionJob(
        project_id=row.project_id,
        action=ExecutionJobAction.coding_run.value,
        payload={},
        status=ExecutionJobStatus.running.value,
        lease_owner="live-worker",
        lease_expires_at=datetime.utcnow() + dt.timedelta(hours=1),
    )
    db_session.add(live)
    await db_session.flush()
    assert await requeue_expired_job(db_session, job_id=live.id) is False
