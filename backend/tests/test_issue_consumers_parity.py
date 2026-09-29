"""JR-M06 consumer parity: metrics computed from bug-type work items.

After JR-M06 every defect consumer reads ``work_items`` with
``type='bug'`` instead of the retired ``issues`` table. This test locks
the contract: on a fixed dataset that mirrors a legacy issues table
(via the JR-M05 status/type mapping) the DORA, quality-trends and
defect-analysis calculators produce exactly the numbers the legacy
Issue-based queries produced at the JR-P00 baseline (git 1eca95a).

Legacy → work-item mapping used throughout (docs/plans/2026-09-28-
jira-replacement/design/M05-issue-mapping.md):
- ``issue_type in ('bug', 'incident')`` → ``type='bug'`` (incident keeps
  an ``incident`` label so the provenance survives the type fold);
- ``status: open/triaged/reopened → needs_triage``, ``resolved → done``,
  ``closed → closed``;
- ``severity`` and the created/updated timestamps carry over as-is.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.defect_analysis.service import DefectAnalysisService
from app.metrics.dora import DORACalculator
from app.metrics.quality_trends import QualityTrendsCalculator
from app.models.release import Release, ReleaseStatus
from app.models.work_item import WorkItem


def _now() -> datetime:
    return datetime.now(UTC)


def _days_ago(days: float) -> datetime:
    return _now() - timedelta(days=days)


async def _add_bug(db, project_id, reporter_id, **kwargs) -> WorkItem:
    kwargs.setdefault("type", "bug")
    kwargs.setdefault("title", "defect")
    kwargs.setdefault("status", "needs_triage")
    item = WorkItem(project_id=project_id, reporter_id=reporter_id, **kwargs)
    db.add(item)
    await db.flush()
    return item


async def _add_release(db, project_id, **kwargs) -> Release:
    kwargs.setdefault("name", "parity release")
    kwargs.setdefault("version", f"v-{_now().timestamp()}")
    release = Release(project_id=project_id, **kwargs)
    db.add(release)
    await db.flush()
    return release


@pytest.mark.asyncio
async def test_dora_metrics_match_legacy_issue_semantics(
    db_session, seed_project, seed_user
):
    """CFR + MTTR identical to the legacy Issue queries on 1eca95a."""
    # --- change failure rate: 2 releases, 1 followed by a defect ---
    await _add_release(
        db_session,
        seed_project.id,
        status=ReleaseStatus.released.value,
        released_at=_days_ago(5),
    )
    await _add_release(
        db_session,
        seed_project.id,
        status=ReleaseStatus.released.value,
        released_at=_days_ago(10),
    )
    # Legacy: issue(issue_type='bug') opened after release #1 -> failed.
    await _add_bug(db_session, seed_project.id, seed_user.id, created_at=_days_ago(2))
    # Legacy: issue(issue_type='task') did not count -> task items don't either.
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        type="task",
        title="not a defect",
        created_at=_days_ago(4),
    )
    # Legacy: incident counted as failure; the fold keeps it in the bug set.
    # Opened 8d ago -> inside release #2's 7-day follow-up window.
    await _add_bug(db_session, seed_project.id, seed_user.id, created_at=_days_ago(8))

    calc = DORACalculator(db_session)
    cfr = await calc._change_failure_rate(seed_project.id, days=90)
    assert cfr["total_releases"] == 2
    assert cfr["failed_count"] == 2
    assert cfr["rate_pct"] == 100.0

    # --- time to restore: severity critical/high, done/closed only ---
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="critical",
        status="done",  # legacy 'resolved'
        created_at=_days_ago(2),
        updated_at=_days_ago(1),  # 24h
    )
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="high",
        status="closed",
        created_at=_days_ago(4),
        updated_at=_days_ago(2),  # 48h
    )
    # Excluded: legacy 'open' (needs_triage) and low severity.
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="critical",
        status="needs_triage",
        created_at=_days_ago(2),
    )
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="minor",
        status="done",
        created_at=_days_ago(2),
        updated_at=_days_ago(1),
    )

    mttr = await calc._time_to_restore(seed_project.id, days=90)
    assert mttr["summary"]["count"] == 2
    assert mttr["median_hours"] == pytest.approx(36.0, abs=0.1)
    assert mttr["median_days"] == pytest.approx(1.5, abs=0.01)


@pytest.mark.asyncio
async def test_quality_trends_defect_metrics_match_legacy_issue_semantics(
    db_session, seed_project, seed_user
):
    """Defect density/escape rate identical to the legacy Issue queries."""
    # 3 defects inside the window, 1 in the previous window.
    await _add_bug(db_session, seed_project.id, seed_user.id, created_at=_days_ago(1))
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        severity="high",
        created_at=_days_ago(2),
    )
    await _add_bug(db_session, seed_project.id, seed_user.id, created_at=_days_ago(3))
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        created_at=_days_ago(100),  # previous period
    )
    # Non-defect work items never counted.
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        type="story",
        requirement_kind="functional",
        title="feature",
        created_at=_days_ago(1),
    )

    metrics = await QualityTrendsCalculator(db_session).calculate(
        seed_project.id, days=90
    )
    density = metrics["defect_density"]
    assert density["current_count"] == 3
    assert density["previous_count"] == 1
    assert density["trend_pct"] == 200.0
    assert sum(w["count"] for w in density["weekly"]) == 3

    # Escape rate: critical/high severity defects count as escaped.
    escape = metrics["defect_escape_rate"]
    assert escape["total_defects"] == 3
    assert escape["escaped_count"] == 1
    assert escape["rate_pct"] == 33.3


@pytest.mark.asyncio
async def test_defect_analysis_metrics_match_legacy_issue_semantics(
    db_session, seed_project, seed_user
):
    """Defect totals/buckets identical to the legacy Issue queries."""
    await _add_bug(
        db_session, seed_project.id, seed_user.id, status="needs_triage"
    )  # legacy open
    await _add_bug(
        db_session, seed_project.id, seed_user.id, status="needs_validation"
    )  # legacy in_review
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        status="done",  # legacy resolved
        created_at=_days_ago(2),
        updated_at=_days_ago(1),
    )
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        status="closed",
        created_at=_days_ago(2),
        updated_at=_days_ago(1),  # 24h — keep avg_resolution_days at 1.0
    )
    await _add_bug(
        db_session,
        seed_project.id,
        seed_user.id,
        type="task",
        title="not a defect",
        status="in_progress",
    )

    metrics = await DefectAnalysisService(db_session).get_metrics(seed_project.id)
    assert metrics.total_defects == 4
    assert metrics.open_defects == 2
    assert metrics.resolved_defects == 1
    assert metrics.closed_defects == 1
    assert metrics.avg_resolution_days == pytest.approx(1.0, abs=0.1)
