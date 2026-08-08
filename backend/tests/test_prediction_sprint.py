"""Tests for sprint completion prediction."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.metrics.prediction import PredictionEngine
from app.models.sprint import Sprint, SprintItem, SprintItemStatus, SprintStatus


@pytest.mark.asyncio
async def test_sprint_not_found(db_session):
    engine = PredictionEngine(db_session)
    result = await engine.predict_sprint_completion(uuid.uuid4())
    assert result["error"] == "Sprint not found"


@pytest.mark.asyncio
async def test_predicts_completed_sprint(db_session, seed_project):
    sprint = Sprint(
        project_id=seed_project.id, name="Sprint 1", status=SprintStatus.active.value,
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 7),
    )
    db_session.add(sprint)
    await db_session.flush()

    for i in range(3):
        db_session.add(SprintItem(
            sprint_id=sprint.id, title=f"item {i}", status=SprintItemStatus.done.value,
        ))
    await db_session.flush()

    engine = PredictionEngine(db_session)
    result = await engine.predict_sprint_completion(sprint.id)
    assert result["total_items"] == 3
    assert result["completed_items"] == 3
    assert result["remaining_items"] == 0
    assert result["completion_probability"] == 1.0


@pytest.mark.asyncio
async def test_predicts_partially_done_sprint(db_session, seed_project):
    # Use a future end date so days_remaining > 0 and the probability path runs.
    future_end = (datetime.now(UTC).date() + timedelta(days=7))
    sprint = Sprint(
        project_id=seed_project.id, name="Sprint 2", status=SprintStatus.active.value,
        start_date=datetime.now(UTC).date(), end_date=future_end,
    )
    db_session.add(sprint)
    await db_session.flush()

    db_session.add(SprintItem(sprint_id=sprint.id, title="done", status=SprintItemStatus.done.value))
    db_session.add(SprintItem(sprint_id=sprint.id, title="todo", status=SprintItemStatus.todo.value))
    await db_session.flush()

    engine = PredictionEngine(db_session)
    result = await engine.predict_sprint_completion(sprint.id)
    assert result["total_items"] == 2
    assert result["completed_items"] == 1
    assert result["remaining_items"] == 1
    assert 0 < result["completion_probability"] <= 1.0
    assert result["risk_factors"] is not None
