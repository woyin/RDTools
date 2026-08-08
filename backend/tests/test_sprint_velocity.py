"""Tests for sprint velocity and burndown calculation."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.metrics.sprint_velocity import SprintVelocityCalculator
from app.models.sprint import Sprint, SprintItem, SprintItemStatus, SprintStatus
from app.models.work_item import WorkItem


async def _make_sprint(db, project_id, name="Sprint 1", status=SprintStatus.completed.value):
    sprint = Sprint(
        project_id=project_id,
        name=name,
        status=status,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 7),
    )
    db.add(sprint)
    await db.flush()
    return sprint


async def _add_item(db, sprint, *, points, status=SprintItemStatus.done.value, updated_at=None):
    wi = WorkItem(
        project_id=sprint.project_id,
        title="t",
        type="task",
        status="done" if status == SprintItemStatus.done.value else "in_progress",
        original_estimate=points,
    )
    db.add(wi)
    await db.flush()
    if updated_at:
        # Only meaningful for burndown; WorkItem.updated_at is server-defaulted.
        pass
    item = SprintItem(
        sprint_id=sprint.id,
        work_item_id=wi.id,
        title="t",
        status=status,
    )
    db.add(item)
    await db.flush()
    return item, wi


@pytest.mark.asyncio
async def test_sprint_not_found(db_session):
    calc = SprintVelocityCalculator(db_session)
    result = await calc.get_sprint_velocity(uuid.uuid4())
    assert result["error"] == "Sprint not found"


@pytest.mark.asyncio
async def test_velocity_computes_planned_and_completed(db_session, seed_project):
    sprint = await _make_sprint(db_session, seed_project.id)
    await _add_item(db_session, sprint, points=5, status=SprintItemStatus.done.value)
    await _add_item(db_session, sprint, points=3, status=SprintItemStatus.todo.value)

    calc = SprintVelocityCalculator(db_session)
    result = await calc.get_sprint_velocity(sprint.id)
    assert result["planned_points"] == 8
    assert result["completed_points"] == 5
    assert result["completed_items"] == 1
    assert result["total_items"] == 2
    assert result["completion_rate_pct"] == 62.5


@pytest.mark.asyncio
async def test_velocity_zero_planned_returns_zero_rate(db_session, seed_project):
    sprint = await _make_sprint(db_session, seed_project.id)
    calc = SprintVelocityCalculator(db_session)
    result = await calc.get_sprint_velocity(sprint.id)
    assert result["planned_points"] == 0
    assert result["completion_rate_pct"] == 0


@pytest.mark.asyncio
async def test_velocity_trend_averages_completed(db_session, seed_project):
    s1 = await _make_sprint(db_session, seed_project.id, name="S1")
    await _add_item(db_session, s1, points=4, status=SprintItemStatus.done.value)
    s2 = await _make_sprint(db_session, seed_project.id, name="S2")
    await _add_item(db_session, s2, points=6, status=SprintItemStatus.done.value)

    calc = SprintVelocityCalculator(db_session)
    result = await calc.get_velocity_trend(seed_project.id)
    assert len(result["sprints"]) == 2
    assert result["avg_velocity"] == 5.0


@pytest.mark.asyncio
async def test_burndown_missing_dates(db_session, seed_project):
    sprint = Sprint(project_id=seed_project.id, name="No dates", status=SprintStatus.active.value)
    db_session.add(sprint)
    await db_session.flush()

    calc = SprintVelocityCalculator(db_session)
    result = await calc.get_burndown(sprint.id)
    assert result["error"] == "Sprint missing start/end dates"


@pytest.mark.asyncio
async def test_burndown_builds_daily_series(db_session, seed_project):
    sprint = await _make_sprint(db_session, seed_project.id)
    await _add_item(db_session, sprint, points=7, status=SprintItemStatus.done.value)

    calc = SprintVelocityCalculator(db_session)
    result = await calc.get_burndown(sprint.id)
    assert result["total_points"] == 7
    assert result["sprint_days"] == 7
    assert len(result["daily"]) == 7
    assert result["daily"][0]["day"] == 1
    assert result["daily"][-1]["day"] == 7
