"""Extra coverage tests for app.defect_analysis.service (metrics, trend, distribution).

JR-M06: defects are work items with type=bug (JR-M05 folded issues into
work items); the old issue statuses map through the M05 vocabulary.
"""

import uuid
from datetime import date, datetime, time, timedelta

import pytest

from app.defect_analysis.service import DefectAnalysisService
from app.models.work_item import WorkItem
from app.work_items.keys import allocate_work_item_number


async def _bug(db, project_id, reporter_id, *, type="bug", status="needs_triage",
               severity=None, owner_id=None, created_at=None, updated_at=None):
    """Create a defect work item (the pre-M06 Issue test fixture)."""

    item = WorkItem(
        project_id=project_id,
        number=await allocate_work_item_number(db, project_id),
        type=type,
        title=f"defect {uuid.uuid4().hex[:6]}",
        description=None,
        status=status,
        severity=severity,
        owner_id=owner_id,
        reporter_id=reporter_id,
        created_at=created_at,
        updated_at=updated_at,
    )
    db.add(item)
    await db.flush()
    return item


@pytest.mark.asyncio
async def test_metrics_counts_all_status_buckets(db_session, seed_user, seed_project):
    now = datetime.now()
    two_days_ago = now - timedelta(days=2)
    await _bug(db_session, seed_project.id, seed_user.id, status="needs_triage")
    await _bug(db_session, seed_project.id, seed_user.id, status="in_progress")
    await _bug(db_session, seed_project.id, seed_user.id, status="needs_triage")
    await _bug(db_session, seed_project.id, seed_user.id, status="done",
               created_at=two_days_ago, updated_at=now)
    await _bug(db_session, seed_project.id, seed_user.id, status="done")
    await _bug(db_session, seed_project.id, seed_user.id, status="closed")
    # Non-defect work item must be excluded
    await _bug(db_session, seed_project.id, seed_user.id, status="needs_triage",
               type="task")

    metrics = await DefectAnalysisService(db_session).get_metrics(seed_project.id)
    assert metrics.total_defects == 6
    assert metrics.open_defects == 3  # needs_triage x2 + in_progress
    assert metrics.resolved_defects == 2
    assert metrics.closed_defects == 1
    # One resolved bug lived 2 days; the others contribute ~0
    assert metrics.avg_resolution_days == pytest.approx(2 / 3, abs=0.1)


@pytest.mark.asyncio
async def test_trend_opened_resolved_and_clamp(db_session, seed_user, seed_project):
    today = date.today()

    def dt(d: date, hour: int) -> datetime:
        return datetime.combine(d, time(hour, 0))

    # Resolved before the window opened -> drives cumulative below zero (clamped to 0)
    await _bug(db_session, seed_project.id, seed_user.id, status="closed",
               created_at=dt(today - timedelta(days=10), 12),
               updated_at=dt(today - timedelta(days=6), 12))
    # Opened inside the window, still open
    await _bug(db_session, seed_project.id, seed_user.id, status="needs_triage",
               created_at=dt(today - timedelta(days=3), 9),
               updated_at=dt(today - timedelta(days=3), 9))
    # Opened inside the window, resolved later inside the window
    await _bug(db_session, seed_project.id, seed_user.id, status="done",
               created_at=dt(today - timedelta(days=3), 10),
               updated_at=dt(today - timedelta(days=1), 8))

    trend = await DefectAnalysisService(db_session).get_trend(seed_project.id, days=7)
    points = {p.date: p for p in trend.trend}
    assert len(points) == 8

    clamp_point = points[today - timedelta(days=6)]
    assert (clamp_point.opened, clamp_point.resolved) == (0, 1)
    assert clamp_point.cumulative_open == 0  # clamped from -1

    opened_point = points[today - timedelta(days=3)]
    assert (opened_point.opened, opened_point.resolved) == (2, 0)
    assert opened_point.cumulative_open == 2

    resolved_point = points[today - timedelta(days=1)]
    assert (resolved_point.opened, resolved_point.resolved) == (0, 1)
    assert resolved_point.cumulative_open == 1


@pytest.mark.asyncio
async def test_distribution_buckets(db_session, seed_user, seed_project):
    await _bug(db_session, seed_project.id, seed_user.id,
               status="needs_triage", severity="major", owner_id=seed_user.id)
    await _bug(db_session, seed_project.id, seed_user.id,
               status="closed", severity="major")
    await _bug(db_session, seed_project.id, seed_user.id,
               status="needs_triage")  # no severity

    dist = await DefectAnalysisService(db_session).get_distribution(seed_project.id)
    assert dist.by_severity == {"major": 2, "unspecified": 1}
    assert dist.by_status == {"needs_triage": 2, "closed": 1}
    assert dist.by_assignee == {str(seed_user.id): 1, "unassigned": 2}
