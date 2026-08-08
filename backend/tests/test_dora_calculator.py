"""Tests for DORA metrics calculator."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.metrics.dora import DORACalculator
from app.models.release import Release, ReleaseStatus


class TestClassify:
    def test_elite(self):
        assert DORACalculator._classify(
            {"per_day": 2.0}, {"median_days": 0.5},
            {"rate_pct": 2.0}, {"median_hours": 0.5},
        ) == "elite"

    def test_low(self):
        assert DORACalculator._classify(
            {"per_day": 0, "per_week": 0, "count": 1}, {"median_days": 200},
            {"rate_pct": 50}, {"median_hours": 5000},
        ) == "low"


@pytest.mark.asyncio
async def test_calculate_orchestrates_sub_methods(db_session, seed_project):
    calc = DORACalculator(db_session)
    calc._deployment_frequency = _async_return({"per_day": 1.0, "count": 3})
    calc._lead_time_for_changes = _async_return({"median_days": 2.0})
    calc._change_failure_rate = _async_return({"rate_pct": 10.0})
    calc._time_to_restore = _async_return({"median_hours": 12.0})

    result = await calc.calculate(seed_project.id, days=90)
    assert result["project_id"] == str(seed_project.id)
    assert result["deployment_frequency"]["count"] == 3
    assert result["performance_level"] in {"elite", "high", "medium", "low"}


@pytest.mark.asyncio
async def test_deployment_frequency_counts_released(db_session, seed_project):
    now = datetime.now(UTC)
    for i in range(3):
        db_session.add(Release(
            project_id=seed_project.id,
            name=f"v{i}",
            version=f"1.0.{i}",
            status=ReleaseStatus.released.value,
            released_at=now - timedelta(days=i),
        ))
    await db_session.flush()

    calc = DORACalculator(db_session)
    result = await calc._deployment_frequency(seed_project.id, days=90)
    assert result["count"] == 3
    assert result["per_day"] > 0


@pytest.mark.asyncio
async def test_deployment_frequency_ignores_non_released(db_session, seed_project):
    db_session.add(Release(
        project_id=seed_project.id, name="plan", version="1.0.0",
        status=ReleaseStatus.planning.value, released_at=datetime.now(UTC),
    ))
    await db_session.flush()

    calc = DORACalculator(db_session)
    result = await calc._deployment_frequency(seed_project.id, days=90)
    assert result["count"] == 0


def _async_return(value):
    async def _inner(*args, **kwargs):
        return value
    return _inner
