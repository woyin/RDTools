"""Real-PostgreSQL regressions for tz-aware values written to naive columns.

Every column touched here is a plain ``timestamp`` (``DateTime`` without a
zone). asyncpg refuses a tz-aware bind value for those columns, so the write
path failed at flush time with a DataError. SQLite accepts the value, which is
why these tests live in the postgres package.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.automations import ai_drafts
from app.automations.router import cancel_automation_run, simulate_automation_rule
from app.automations.schemas import AutomationRunCreate
from app.code_agent.service import CodeAgentService
from app.core.config import get_settings
from app.execution import circuit_breaker
from app.execution import worker as worker_module
from app.integrations.router import sync_integration
from app.models.agent_run import AgentRun
from app.models.approval import ApprovalRequest
from app.models.automation import AutomationRule, AutomationRun
from app.models.coding_agent_run import CodingAgentRun
from app.models.execution_job import ExecutionJob
from app.models.integration import Integration
from app.models.milestone import Milestone
from app.models.project import Project
from app.models.user import User
from app.projects import service as projects_service
from app.scheduler import workspace_sweeper


def _assert_naive(value) -> None:
    assert value is not None, "timestamp was never stamped"
    assert value.tzinfo is None, f"expected a naive UTC timestamp, got {value!r}"


async def _seed(db: AsyncSession) -> tuple[User, Project]:
    tag = uuid.uuid4().hex[:8]
    user = User(username=f"t11-{tag}", email=f"t11-{tag}@example.test", role="admin")
    db.add(user)
    await db.flush()
    project = Project(
        name=f"T11 {tag}", key=f"T{tag[:5].upper()}", owner_id=user.id,
    )
    db.add(project)
    await db.flush()
    return user, project


@pytest.mark.asyncio
async def test_completing_a_milestone_stamps_a_naive_completed_at(
    pg_session: AsyncSession,
) -> None:
    _user, project = await _seed(pg_session)
    milestone = Milestone(project_id=project.id, name="T11 milestone")
    pg_session.add(milestone)
    await pg_session.flush()

    await projects_service.update_milestone(
        pg_session, project.id, milestone.id, {"status": "completed"},
    )

    stamp = (
        await pg_session.execute(
            select(Milestone.completed_at).where(Milestone.id == milestone.id)
        )
    ).scalar_one()
    _assert_naive(stamp)


@pytest.mark.asyncio
async def test_sweeping_stale_approvals_stamps_naive_times(
    pg_session: AsyncSession, monkeypatch, tmp_path,
) -> None:
    user, project = await _seed(pg_session)
    approval = ApprovalRequest(
        project_id=project.id,
        entity_type="agent_run",
        title="T11 approval",
        requester_id=user.id,
        status="pending",
    )
    pg_session.add(approval)
    await pg_session.flush()
    run = AgentRun(
        project_id=project.id,
        user_id=user.id,
        goal="T11 stale run",
        status="awaiting_approval",
        approval_request_id=approval.id,
        created_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=3),
    )
    pg_session.add(run)
    await pg_session.flush()
    monkeypatch.setattr(
        get_settings().code_agent, "workspace_root", str(tmp_path / "workspaces")
    )

    stats = await workspace_sweeper.sweep_workspaces(
        db=pg_session, project_id=project.id,
    )

    assert stats["auto_rejected"] == 1
    decided = (
        await pg_session.execute(
            select(ApprovalRequest.decided_at).where(ApprovalRequest.id == approval.id)
        )
    ).scalar_one()
    finished = (
        await pg_session.execute(
            select(AgentRun.finished_at).where(AgentRun.id == run.id)
        )
    ).scalar_one()
    _assert_naive(decided)
    _assert_naive(finished)


@pytest.mark.asyncio
async def test_syncing_an_integration_stamps_a_naive_last_sync_at(
    pg_session: AsyncSession,
) -> None:
    user, project = await _seed(pg_session)
    integration = Integration(
        project_id=project.id,
        integration_type="generic_webhook",
        name="T11 integration",
        webhook_token=uuid.uuid4().hex,
    )
    pg_session.add(integration)
    await pg_session.flush()

    await sync_integration(integration.id, db=pg_session, current_user=user)

    stamp = (
        await pg_session.execute(
            select(Integration.last_sync_at).where(Integration.id == integration.id)
        )
    ).scalar_one()
    _assert_naive(stamp)


@pytest.mark.asyncio
async def test_automation_run_timestamps_are_naive_on_every_path(
    pg_session: AsyncSession,
) -> None:
    user, project = await _seed(pg_session)
    rule = AutomationRule(
        project_id=project.id,
        name="T11 rule",
        trigger="work_item_updated",
        action="generate_ai_draft",
        created_by_id=user.id,
    )
    pg_session.add(rule)
    await pg_session.flush()

    def _run(dedupe_key: str, status: str = "pending") -> AutomationRun:
        return AutomationRun(
            rule_id=rule.id,
            status=status,
            idempotency_key=ai_drafts.automation_idempotency_key(dedupe_key),
        )

    # 1. Cancel hook (app/automations/ai_drafts.py).
    cancelled = _run("t11-cancel")
    pg_session.add(cancelled)
    await pg_session.flush()
    await ai_drafts.mark_ai_automation_cancelled(
        pg_session, {"dedupe_key": "t11-cancel"},
    )
    await pg_session.flush()

    # 2. Terminal outcome helper (app/automations/ai_drafts.py).
    finished = _run("t11-finish")
    pg_session.add(finished)
    await pg_session.flush()
    ai_drafts._finish_run(
        finished, ai_drafts._RunOutcome("success", "已生成待审阅草稿", None),
    )
    await pg_session.flush()

    # 3. Worker failure settlement (app/execution/worker.py).
    failed = _run("t11-failed")
    pg_session.add(failed)
    await pg_session.flush()
    await worker_module._mark_automation_run_failed(
        pg_session, {"dedupe_key": "t11-failed"}, RuntimeError("boom"),
    )
    await pg_session.flush()

    # 4. Cancel endpoint (app/automations/router.py).
    cancellable = _run("t11-endpoint")
    pg_session.add(cancellable)
    await pg_session.flush()
    job = ExecutionJob(
        project_id=project.id, action="ai_automation", payload={}, status="pending",
    )
    pg_session.add(job)
    await pg_session.flush()
    cancelled_via_api = await pg_session.get(AutomationRun, cancellable.id)
    cancelled_via_api.job_id = job.id
    await pg_session.flush()
    await cancel_automation_run(
        rule.id, cancellable.id, db=pg_session, current_user=user,
    )

    # 5. Simulate endpoint inserts an already-settled run.
    preview_rule = AutomationRule(
        project_id=project.id,
        name="T11 preview",
        trigger="manual",
        action="notify_owner",
        created_by_id=user.id,
    )
    pg_session.add(preview_rule)
    await pg_session.flush()
    preview = await simulate_automation_rule(
        preview_rule.id, AutomationRunCreate(), db=pg_session, current_user=user,
    )
    preview_id = preview.id

    rows = (
        await pg_session.execute(
            select(AutomationRun.id, AutomationRun.executed_at).where(
                AutomationRun.id.in_(
                    [cancelled.id, finished.id, failed.id, cancellable.id, preview_id]
                )
            )
        )
    ).all()
    stamps = dict(rows)
    for run_id in (cancelled.id, finished.id, failed.id, cancellable.id, preview_id):
        _assert_naive(stamps[run_id])


@pytest.mark.asyncio
async def test_coding_agent_execution_stamps_naive_times(
    pg_session: AsyncSession, pg_session_factory, monkeypatch, tmp_path,
) -> None:
    user, project = await _seed(pg_session)
    run = CodingAgentRun(
        project_id=project.id,
        user_id=user.id,
        agent_name="mock",
        prompt="do it",
        workspace_path=str(tmp_path / "workspace"),
    )
    pg_session.add(run)
    await pg_session.commit()

    service = CodeAgentService(pg_session)
    service._session_factory = pg_session_factory

    async def _explode(*_args, **_kwargs):
        raise RuntimeError("agent exploded")

    monkeypatch.setattr(service, "_run_agent_once", _explode)

    await service._execute(run.id, None, "do it", str(tmp_path / "workspace"), 5)

    async with pg_session_factory() as check:
        stored = await check.get(CodingAgentRun, run.id)
        assert stored.status == "failed"
        _assert_naive(stored.started_at)
        _assert_naive(stored.finished_at)


@pytest.mark.asyncio
async def test_freezing_a_job_stamps_a_naive_updated_at(
    pg_session: AsyncSession,
) -> None:
    _user, project = await _seed(pg_session)
    job = ExecutionJob(
        project_id=project.id, action="ai_automation", payload={}, status="pending",
    )
    pg_session.add(job)
    await pg_session.flush()

    await circuit_breaker.freeze_job_for_budget(pg_session, job)

    stamp = (
        await pg_session.execute(
            select(ExecutionJob.updated_at).where(ExecutionJob.id == job.id)
        )
    ).scalar_one()
    _assert_naive(stamp)
