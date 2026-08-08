"""Tests for quality trends metrics calculation."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.metrics.quality_trends import QualityTrendsCalculator
from app.models.issue import Issue
from app.models.test_case import TestCase
from app.models.test_run import TestRun as _TestRun
from app.models.test_run import TestRunStatus as _TestRunStatus


@pytest.mark.asyncio
async def test_empty_project_returns_zeroes(db_session, seed_project):
    calc = QualityTrendsCalculator(db_session)
    result = await calc.calculate(seed_project.id, days=90)
    assert result["project_id"] == str(seed_project.id)
    assert result["defect_density"]["current_count"] == 0
    assert result["defect_density"]["previous_count"] == 0
    assert result["defect_escape_rate"]["total_defects"] == 0
    assert result["test_coverage_trend"]["total_test_cases"] == 0


@pytest.mark.asyncio
async def test_defect_density_counts_bugs(db_session, seed_project, seed_user):
    now = datetime.now(UTC)
    for i in range(3):
        db_session.add(Issue(
            project_id=seed_project.id,
            issue_key=f"BUG-{i}",
            summary=f"bug {i}",
            issue_type="bug",
            created_at=now - timedelta(days=i),
            reporter_id=seed_user.id,
        ))
    await db_session.flush()

    calc = QualityTrendsCalculator(db_session)
    result = await calc.calculate(seed_project.id, days=90)
    dd = result["defect_density"]
    assert dd["current_count"] == 3
    assert dd["previous_count"] == 0
    assert dd["trend_pct"] == 100.0
    assert dd["weekly"]  # at least one week bucket


@pytest.mark.asyncio
async def test_defect_escape_rate_counts_high_severity(db_session, seed_project, seed_user):
    now = datetime.now(UTC)
    for i, sev in enumerate(["critical", "high", "low", "medium"]):
        db_session.add(Issue(
            project_id=seed_project.id,
            issue_key=f"BUG-ES-{i}",
            summary=f"bug {i}",
            issue_type="bug",
            severity=sev,
            created_at=now,
            reporter_id=seed_user.id,
        ))
    await db_session.flush()

    calc = QualityTrendsCalculator(db_session)
    result = await calc.calculate(seed_project.id, days=90)
    der = result["defect_escape_rate"]
    assert der["total_defects"] == 4
    assert der["escaped_count"] == 2  # critical + high
    assert der["rate_pct"] == 50.0


@pytest.mark.asyncio
async def test_test_coverage_trend_counts_cases_and_runs(db_session, seed_project):
    now = datetime.now(UTC)
    for i in range(2):
        db_session.add(TestCase(
            project_id=seed_project.id,
            title=f"TC-{i}",
            created_at=now,
        ))
    db_session.add(_TestRun(
        project_id=seed_project.id,
        name="run-1",
        status=_TestRunStatus.completed.value,
        created_at=now,
    ))
    await db_session.flush()

    calc = QualityTrendsCalculator(db_session)
    result = await calc.calculate(seed_project.id, days=90)
    tc = result["test_coverage_trend"]
    assert tc["total_test_cases"] == 2
    assert tc["completed_test_runs"] == 1
    assert tc["weekly"]
