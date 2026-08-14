"""Extra coverage tests for app.defect_analysis.service (metrics, trend, distribution)."""

import uuid
from datetime import date, datetime, time, timedelta

import pytest

from app.defect_analysis.service import DefectAnalysisService
from app.models.issue import Issue


def _bug(project_id, reporter_id, *, status="open", severity=None, assignee_id=None,
         created_at=None, updated_at=None, issue_type="bug"):
    return Issue(
        project_id=project_id,
        issue_key=f"T-{uuid.uuid4().hex[:10].upper()}",
        issue_type=issue_type,
        summary=f"defect {uuid.uuid4().hex[:6]}",
        status=status,
        severity=severity,
        assignee_id=assignee_id,
        reporter_id=reporter_id,
        created_at=created_at,
        updated_at=updated_at,
    )


@pytest.mark.asyncio
async def test_metrics_counts_all_status_buckets(db_session, seed_user, seed_project):
    now = datetime.now()
    two_days_ago = now - timedelta(days=2)
    bugs = [
        _bug(seed_project.id, seed_user.id, status="open"),
        _bug(seed_project.id, seed_user.id, status="in_progress"),
        _bug(seed_project.id, seed_user.id, status="reopened"),
        _bug(seed_project.id, seed_user.id, status="resolved",
             created_at=two_days_ago, updated_at=now),
        _bug(seed_project.id, seed_user.id, status="resolved"),
        _bug(seed_project.id, seed_user.id, status="closed"),
        # Non-bug issue must be excluded
        _bug(seed_project.id, seed_user.id, status="open", issue_type="story"),
    ]
    for b in bugs:
        db_session.add(b)
    await db_session.flush()

    metrics = await DefectAnalysisService(db_session).get_metrics(seed_project.id)
    assert metrics.total_defects == 6
    assert metrics.open_defects == 3  # open + in_progress + reopened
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
    db_session.add(_bug(
        seed_project.id, seed_user.id, status="closed",
        created_at=dt(today - timedelta(days=10), 12),
        updated_at=dt(today - timedelta(days=6), 12),
    ))
    # Opened inside the window, still open
    db_session.add(_bug(
        seed_project.id, seed_user.id, status="open",
        created_at=dt(today - timedelta(days=3), 9),
        updated_at=dt(today - timedelta(days=3), 9),
    ))
    # Opened inside the window, resolved later inside the window
    db_session.add(_bug(
        seed_project.id, seed_user.id, status="resolved",
        created_at=dt(today - timedelta(days=3), 10),
        updated_at=dt(today - timedelta(days=1), 8),
    ))
    await db_session.flush()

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
    db_session.add(_bug(seed_project.id, seed_user.id,
                        status="open", severity="major", assignee_id=seed_user.id))
    db_session.add(_bug(seed_project.id, seed_user.id,
                        status="closed", severity="major"))
    db_session.add(_bug(seed_project.id, seed_user.id, status="open"))  # no severity
    await db_session.flush()

    dist = await DefectAnalysisService(db_session).get_distribution(seed_project.id)
    assert dist.by_severity == {"major": 2, "unspecified": 1}
    assert dist.by_status == {"open": 2, "closed": 1}
    assert dist.by_assignee == {str(seed_user.id): 1, "unassigned": 2}
