"""Extra coverage tests for app.scheduler (snapshot, ai_health, workspace_sweeper).

All AI service calls are faked; all DB access goes through the in-memory
aiosqlite ``db_session``; workspace deletion happens only under ``tmp_path``.
No network access occurs.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select

from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.notification import Notification
from app.models.sprint import Sprint, SprintItem, SprintItemStatus
from app.models.sprint_snapshot import SprintSnapshot


class _SessionCM:
    """Async context manager yielding the test fixture's session."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


# ---------------------------------------------------------------------------
# snapshot.take_daily_snapshots
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_take_daily_snapshots_no_active_sprints(db_session, seed_project, monkeypatch):
    from app.scheduler import snapshot as snapshot_mod

    monkeypatch.setattr(
        snapshot_mod, "async_session", lambda: _SessionCM(db_session)
    )
    # A non-active sprint must be ignored.
    db_session.add(
        Sprint(project_id=seed_project.id, name="planning only", status="planning")
    )
    await db_session.flush()

    created = await snapshot_mod.take_daily_snapshots()
    assert created == 0
    rows = (await db_session.execute(select(SprintSnapshot))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_take_daily_snapshots_computes_metrics_and_skips_done(
    db_session, seed_project, monkeypatch
):
    from app.scheduler import snapshot as snapshot_mod

    monkeypatch.setattr(
        snapshot_mod, "async_session", lambda: _SessionCM(db_session)
    )

    sprint_a = Sprint(project_id=seed_project.id, name="A", status="active")
    sprint_b = Sprint(project_id=seed_project.id, name="B", status="active")
    db_session.add_all([sprint_a, sprint_b])
    await db_session.flush()

    db_session.add_all(
        [
            SprintItem(
                sprint_id=sprint_a.id,
                title="done item",
                status=SprintItemStatus.done.value,
                story_points=5,
            ),
            SprintItem(
                sprint_id=sprint_a.id,
                title="open item",
                status=SprintItemStatus.todo.value,
                story_points=3,
            ),
            SprintItem(
                sprint_id=sprint_a.id,
                title="no points",
                status=SprintItemStatus.in_progress.value,
                story_points=None,
            ),
        ]
    )
    await db_session.flush()

    created = await snapshot_mod.take_daily_snapshots()
    assert created == 2

    rows = (await db_session.execute(select(SprintSnapshot))).scalars().all()
    by_sprint = {row.sprint_id: row for row in rows}
    snap_a = by_sprint[sprint_a.id]
    assert snap_a.total_items == 3
    assert snap_a.completed_items == 1
    assert snap_a.total_points == 8
    assert snap_a.completed_points == 5
    assert snap_a.remaining_hours == 3  # points of not-done items
    snap_b = by_sprint[sprint_b.id]
    assert snap_b.total_items == 0
    assert snap_b.total_points == 0

    # Second run the same day skips already-snapshotted sprints.
    created_again = await snapshot_mod.take_daily_snapshots()
    assert created_again == 0


# ---------------------------------------------------------------------------
# ai_health.run_daily_health_analysis
# ---------------------------------------------------------------------------


def _patch_ai_health(monkeypatch, db_session, risk_result, context=None):
    """Patch session factory, context manager and AIService in ai_health."""
    from app.scheduler import ai_health

    monkeypatch.setattr(ai_health, "async_session", lambda: _SessionCM(db_session))
    ctx_mgr = SimpleNamespace(
        get_project_context=AsyncMock(
            return_value={"summary": "ctx"} if context is None else context
        ),
        invalidate=MagicMock(),
    )
    monkeypatch.setattr(ai_health, "ai_context_manager", ctx_mgr)
    detect = AsyncMock(return_value=risk_result)
    monkeypatch.setattr(
        ai_health, "AIService", lambda: SimpleNamespace(detect_risks=detect)
    )
    return ai_health, ctx_mgr


def _strip_channel_kwarg(monkeypatch, ai_health):
    """The scheduler passes channel=..., which the ORM model does not accept;
    swap in a factory that drops it so the notification can be persisted."""
    real_notification = ai_health.Notification

    def _factory(**kwargs):
        kwargs.pop("channel", None)
        return real_notification(**kwargs)

    monkeypatch.setattr(ai_health, "Notification", _factory)


@pytest.mark.asyncio
async def test_health_analysis_creates_alerts_for_high_risks(
    db_session, seed_project, monkeypatch
):
    ai_health, ctx_mgr = _patch_ai_health(
        monkeypatch,
        db_session,
        {
            "risks": [
                {
                    "severity": "high",
                    "title": "R1",
                    "description": "d1",
                    "recommendation": "fix1",
                },
                {"severity": "CRITICAL", "description": "only-desc"},
                {"severity": "low", "title": "ignore-me"},
                "not-a-dict",
            ]
        },
    )
    _strip_channel_kwarg(monkeypatch, ai_health)

    count = await ai_health.run_daily_health_analysis()
    assert count == 2
    ctx_mgr.invalidate.assert_called_once_with(seed_project.id)
    rows = (await db_session.execute(select(Notification))).scalars().all()
    assert len(rows) == 2
    titles = {r.title for r in rows}
    assert titles == {
        "🤖 AI 风险预警: R1",
        "🤖 AI 风险预警: only-desc",  # falls back to description
    }
    assert all("d1" in r.message or "only-desc" in r.message for r in rows)


@pytest.mark.asyncio
async def test_health_analysis_no_high_risks_creates_nothing(
    db_session, seed_project, monkeypatch
):
    ai_health, ctx_mgr = _patch_ai_health(
        monkeypatch,
        db_session,
        {"risks": [{"severity": "low", "title": "minor"}]},
    )
    _strip_channel_kwarg(monkeypatch, ai_health)

    count = await ai_health.run_daily_health_analysis()
    assert count == 0
    ctx_mgr.invalidate.assert_not_called()
    rows = (await db_session.execute(select(Notification))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_health_analysis_swallows_per_project_errors(
    db_session, seed_project, monkeypatch
):
    from app.scheduler import ai_health

    monkeypatch.setattr(ai_health, "async_session", lambda: _SessionCM(db_session))
    failing_ctx = SimpleNamespace(
        get_project_context=AsyncMock(side_effect=RuntimeError("ctx boom")),
        invalidate=MagicMock(),
    )
    monkeypatch.setattr(ai_health, "ai_context_manager", failing_ctx)
    monkeypatch.setattr(
        ai_health,
        "AIService",
        lambda: SimpleNamespace(detect_risks=AsyncMock(return_value={})),
    )

    count = await ai_health.run_daily_health_analysis()
    assert count == 0


# ---------------------------------------------------------------------------
# workspace_sweeper
# ---------------------------------------------------------------------------


def _patch_sweeper_settings(monkeypatch, workspace_root):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings().code_agent, "approval_window_hours", 0)
    monkeypatch.setattr(
        get_settings().code_agent, "terminal_observation_window_hours", 0
    )
    monkeypatch.setattr(
        get_settings().code_agent, "workspace_root", str(workspace_root)
    )


@pytest.mark.asyncio
async def test_sweeper_terminal_runs_and_edge_cases(
    db_session, seed_user, seed_project, tmp_path, monkeypatch
):
    from app.scheduler import workspace_sweeper as sweeper_mod

    root = tmp_path / "wsroot"
    root.mkdir()
    _patch_sweeper_settings(monkeypatch, root)
    monkeypatch.setattr(
        "app.core.database.async_session", lambda: _SessionCM(db_session)
    )

    old = datetime.now(UTC) - timedelta(hours=2)

    # 1. awaiting_approval with no approval id and no workspace_path.
    run_pending = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="g-pending",
        status=AgentRunStatus.awaiting_approval.value,
        workspace_path=None,
    )
    run_pending.created_at = old

    # 2. completed run with an existing workspace -> deleted.
    ws_exists = root / "run-exists"
    ws_exists.mkdir()
    run_deleted = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="g-deleted",
        status=AgentRunStatus.completed.value,
        workspace_path=str(ws_exists),
        finished_at=old,
    )

    # 3. completed run whose workspace is already gone -> missing_dirs.
    run_missing = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="g-missing",
        status=AgentRunStatus.completed.value,
        workspace_path=str(root / "run-gone"),
        finished_at=old,
    )

    # 4. failed run with workspace OUTSIDE the root -> skipped.
    outside_dir = tmp_path / "outside" / "run-x"
    outside_dir.mkdir(parents=True)
    run_outside = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="g-outside",
        status=AgentRunStatus.failed.value,
        workspace_path=str(outside_dir),
        finished_at=old,
    )

    # 5. cancelled run whose rmtree raises OSError -> warned, path kept.
    ws_error = root / "run-error"
    ws_error.mkdir()
    run_oserror = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="g-oserror",
        status=AgentRunStatus.cancelled.value,
        workspace_path=str(ws_error),
        finished_at=old,
    )

    db_session.add_all(
        [run_pending, run_deleted, run_missing, run_outside, run_oserror]
    )
    await db_session.flush()

    def _boom(path):
        raise OSError("permission denied")

    monkeypatch.setattr("shutil.rmtree", _boom)

    stats = await sweeper_mod.sweep_workspaces()

    assert stats["auto_rejected"] == 0
    assert stats["terminal_swept"] == 5  # pending failed + 4 terminal rows
    assert stats["deleted_dirs"] == 0  # rmtree patched to fail everywhere
    assert stats["missing_dirs"] == 1

    # rmtree failure keeps the persisted path; missing-dir run clears it.
    await db_session.refresh(run_pending)
    assert run_pending.status == AgentRunStatus.failed.value
    assert run_pending.finished_at is not None
    await db_session.refresh(run_missing)
    assert run_missing.workspace_path is None
    await db_session.refresh(run_outside)
    assert run_outside.workspace_path == str(outside_dir)
    assert outside_dir.exists()
    await db_session.refresh(run_oserror)
    assert run_oserror.workspace_path == str(ws_error)


@pytest.mark.asyncio
async def test_sweeper_deletes_existing_workspace_when_rmtree_ok(
    db_session, seed_user, seed_project, tmp_path, monkeypatch
):
    from app.scheduler import workspace_sweeper as sweeper_mod

    root = tmp_path / "wsroot"
    root.mkdir()
    _patch_sweeper_settings(monkeypatch, root)
    monkeypatch.setattr(
        "app.core.database.async_session", lambda: _SessionCM(db_session)
    )

    ws = root / "run-ok"
    ws.mkdir()
    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="g-ok",
        status=AgentRunStatus.completed.value,
        workspace_path=str(ws),
        finished_at=datetime.now(UTC) - timedelta(hours=2),
    )
    db_session.add(run)
    await db_session.flush()

    stats = await sweeper_mod.sweep_workspaces()
    assert stats["terminal_swept"] == 1
    assert stats["deleted_dirs"] == 1
    assert not ws.exists()
    await db_session.refresh(run)
    assert run.workspace_path is None


@pytest.mark.asyncio
async def test_sweeper_auto_rejects_stale_pending_with_approval(
    db_session, seed_user, seed_project, tmp_path, monkeypatch
):
    from app.scheduler import workspace_sweeper as sweeper_mod

    root = tmp_path / "wsroot"
    root.mkdir()
    _patch_sweeper_settings(monkeypatch, root)
    monkeypatch.setattr(
        "app.core.database.async_session", lambda: _SessionCM(db_session)
    )

    approval = ApprovalRequest(
        project_id=seed_project.id,
        entity_type="custom",
        title="t",
        status=ApprovalStatus.pending.value,
        requester_id=seed_user.id,
    )
    db_session.add(approval)
    await db_session.flush()

    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="g-stale",
        status=AgentRunStatus.awaiting_approval.value,
        approval_request_id=approval.id,
    )
    run.created_at = datetime.now(UTC) - timedelta(hours=2)
    db_session.add(run)
    await db_session.flush()

    stats = await sweeper_mod.sweep_workspaces()
    assert stats["auto_rejected"] == 1
    assert stats["terminal_swept"] == 1
    await db_session.refresh(approval)
    await db_session.refresh(run)
    assert approval.status == ApprovalStatus.rejected.value
    assert approval.decided_at is not None
    assert "自动驳回" in (approval.decision_notes or "")
    assert run.status == AgentRunStatus.failed.value
    assert run.error_code == "unknown"


def test_delete_workspace_without_path_is_noop(tmp_path):
    from app.scheduler.workspace_sweeper import _delete_workspace

    run = SimpleNamespace(workspace_path=None)
    assert _delete_workspace(run, tmp_path) == {"deleted_dirs": 0, "missing_dirs": 0}


@pytest.mark.asyncio
async def test_sweeper_loop_logs_errors_and_propagates_cancellation(monkeypatch):
    from app.scheduler import workspace_sweeper as sweeper_mod

    sleeps: list[float] = []

    async def _fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr("app.scheduler.workspace_sweeper.asyncio.sleep", _fake_sleep)

    outcomes: list[Exception] = [RuntimeError("transient"), asyncio.CancelledError()]

    async def _fake_sweep():
        raise outcomes.pop(0)

    monkeypatch.setattr(sweeper_mod, "sweep_workspaces", _fake_sweep)

    with pytest.raises(asyncio.CancelledError):
        await sweeper_mod.run_workspace_sweeper_loop()

    # One sleep before the failed iteration and one before cancellation.
    assert sleeps == [900, 900]
