"""ADR-0002 TTL-based workspace sweeper.

Reclaims `workspace_root/run-<uuid>/` directories to keep disk bounded:
- Runs awaiting approval get `approval_window_hours` (default 24h) for the
  user to decide. After the window, the pending approval is auto-rejected
  and the run marked `failed`.
- Runs in any terminal state (completed/failed/cancelled) get
  `terminal_observation_window_hours` (default 1h) before their workspace
  is removed.

Both TTLs are configurable in config.yaml under `code_agent`.

The independent execution scheduler enqueues one durable sweep task per
project and 15-minute window. The Web lifespan never starts this work.
"""
from __future__ import annotations

import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.observability.logging import get_logger
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.approval import ApprovalRequest, ApprovalStatus

logger = get_logger("app.scheduler.workspace_sweeper")


async def _sweep_stale_pending(
    db,
    approval_cutoff: datetime,
    workspace_root: Path,
    stats: dict[str, int],
    project_id: uuid.UUID | None,
) -> None:
    """Auto-reject past-window approvals and fail their runs."""
    conditions = [
        AgentRun.status == AgentRunStatus.awaiting_approval.value,
        AgentRun.created_at < approval_cutoff,
    ]
    if project_id is not None:
        conditions.append(AgentRun.project_id == project_id)
    stale_pending = (await db.execute(select(AgentRun).where(*conditions))).scalars().all()

    # Batch-load the referenced approvals once so we don't issue one SELECT
    # per stale run (N+1) when many runs are swept in a single pass.
    approval_ids = [
        r.approval_request_id for r in stale_pending if r.approval_request_id is not None
    ]
    approvals: dict = {}
    if approval_ids:
        rows = (
            await db.execute(
                select(ApprovalRequest).where(ApprovalRequest.id.in_(approval_ids))
            )
        ).scalars().all()
        approvals = {a.id: a for a in rows}

    for run in stale_pending:
        if run.approval_request_id is not None:
            approval = approvals.get(run.approval_request_id)
            if approval is not None and approval.status == ApprovalStatus.pending.value:
                approval.status = ApprovalStatus.rejected.value
                approval.decision_notes = (
                    approval.decision_notes or ""
                ) + "\n[自动] 审批窗口超时，系统自动驳回。"
                approval.decided_at = datetime.now(UTC).replace(tzinfo=None)
                stats["auto_rejected"] += 1
        run.status = AgentRunStatus.failed.value
        run.error_code = "unknown"
        run.answer = (run.answer or "") + "\n[自动] 审批窗口超时。"
        run.finished_at = run.finished_at or datetime.now(UTC).replace(tzinfo=None)
        stats["terminal_swept"] += 1
        _accumulate_stats(stats, _delete_workspace(run, workspace_root))


async def _sweep_stale_terminal(
    db,
    terminal_cutoff: datetime,
    workspace_root: Path,
    stats: dict[str, int],
    project_id: uuid.UUID | None,
) -> None:
    """Delete workspaces of terminal runs past the observation window."""
    terminal_states = [
        AgentRunStatus.completed.value,
        AgentRunStatus.failed.value,
        AgentRunStatus.cancelled.value,
    ]
    conditions = [
        AgentRun.status.in_(terminal_states),
        AgentRun.finished_at < terminal_cutoff,
        AgentRun.workspace_path.is_not(None),
        ~select(ApprovalRequest.id).where(
            ApprovalRequest.id == AgentRun.approval_request_id,
            ApprovalRequest.status == ApprovalStatus.pending.value,
        ).exists(),
    ]
    if project_id is not None:
        conditions.append(AgentRun.project_id == project_id)
    stale_terminal = (await db.execute(select(AgentRun).where(*conditions))).scalars().all()

    for run in stale_terminal:
        stats["terminal_swept"] += 1
        _accumulate_stats(stats, _delete_workspace(run, workspace_root))


def _accumulate_stats(stats: dict[str, int], delta: dict[str, int]) -> None:
    for key, value in delta.items():
        stats[key] = stats.get(key, 0) + value


async def sweep_workspaces(
    *,
    db: AsyncSession | None = None,
    project_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Reclaim stale workspaces, optionally within one durable job transaction."""
    settings = get_settings().code_agent
    current = (now or datetime.now(UTC)).astimezone(UTC)
    # The columns these cutoffs compare against are naive `timestamp`; a
    # tz-aware bind value makes PostgreSQL reject the query outright.
    approval_cutoff = (current - timedelta(hours=settings.approval_window_hours)).replace(tzinfo=None)
    terminal_cutoff = (current - timedelta(hours=settings.terminal_observation_window_hours)).replace(tzinfo=None)
    workspace_root = Path(settings.workspace_root)

    stats = {"auto_rejected": 0, "terminal_swept": 0, "deleted_dirs": 0, "missing_dirs": 0}
    if db is not None:
        await _sweep_stale_pending(db, approval_cutoff, workspace_root, stats, project_id)
        await _sweep_stale_terminal(db, terminal_cutoff, workspace_root, stats, project_id)
    else:
        from app.core.database import async_session

        async with async_session() as session:
            await _sweep_stale_pending(
                session, approval_cutoff, workspace_root, stats, project_id
            )
            await _sweep_stale_terminal(
                session, terminal_cutoff, workspace_root, stats, project_id
            )
            await session.commit()

    if stats["terminal_swept"] > 0:
        logger.info(
            "workspace_sweeper: reclaimed %d runs (%d auto-rejected, %d dirs deleted, %d missing)",
            stats["terminal_swept"], stats["auto_rejected"],
            stats["deleted_dirs"], stats["missing_dirs"],
        )
    return stats


def _delete_workspace(run: AgentRun, workspace_root: Path) -> dict[str, int]:
    """rmtree the run's workspace dir and clear the persisted path. Idempotent."""
    if not run.workspace_path:
        return {"deleted_dirs": 0, "missing_dirs": 0}
    target = Path(run.workspace_path)
    # Guard: only delete inside workspace_root to avoid tragic mistakes.
    try:
        target.resolve().relative_to(workspace_root.resolve())
    except ValueError:
        logger.warning(
            "workspace_sweeper: run %s path %s is outside workspace_root %s; skipping",
            run.id, target, workspace_root,
        )
        return {"deleted_dirs": 0, "missing_dirs": 0}
    if target.exists():
        try:
            shutil.rmtree(target)
            run.workspace_path = None
            return {"deleted_dirs": 1, "missing_dirs": 0}
        except OSError as exc:
            logger.warning("workspace_sweeper: rmtree %s failed: %s", target, exc)
            return {"deleted_dirs": 0, "missing_dirs": 0}
    run.workspace_path = None
    return {"deleted_dirs": 0, "missing_dirs": 1}
