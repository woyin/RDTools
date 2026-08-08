"""Tests for cycle-time metric backfill."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.metrics.cycle_time import CycleTimeCalculator
from app.models.audit_log import AuditLog
from app.models.dev_metric import WorkItemMetric
from app.models.work_item import WorkItem


@pytest.mark.asyncio
async def test_backfill_writes_metrics_for_completed_items(db_session, seed_project):
    item = WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="t", type="task", status="done")
    db_session.add(item)
    await db_session.flush()

    start = datetime.now(UTC) - timedelta(hours=2)
    end = datetime.now(UTC)
    db_session.add(AuditLog(
        entity_id=str(item.id), entity_type="work_item", action="status_changed",
        changes='{"old":"x","new":"in_progress"}', created_at=start,
    ))
    db_session.add(AuditLog(
        entity_id=str(item.id), entity_type="work_item", action="status_changed",
        changes='{"old":"in_progress","new":"done"}', created_at=end,
    ))
    await db_session.flush()

    calc = CycleTimeCalculator(db_session)
    count = await calc.backfill_metrics(seed_project.id)
    assert count == 1

    metrics = (await db_session.execute(
        select(WorkItemMetric).where(WorkItemMetric.work_item_id == item.id)
    )).scalars().all()
    assert len(metrics) == 1
    assert metrics[0].metric_type == "cycle_time"
    # 2 hours of cycle time should be persisted as 7200 seconds.
    assert abs(metrics[0].value_seconds - 7200.0) < 1.0


@pytest.mark.asyncio
async def test_backfill_skips_completed_items_without_logs(db_session, seed_project):
    item = WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="t", type="task", status="done")
    db_session.add(item)
    await db_session.flush()

    calc = CycleTimeCalculator(db_session)
    count = await calc.backfill_metrics(seed_project.id)
    assert count == 0


@pytest.mark.asyncio
async def test_backfill_skips_already_measured(db_session, seed_project):
    item = WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="t", type="task", status="done")
    db_session.add(item)
    await db_session.flush()

    start = datetime.now(UTC) - timedelta(hours=1)
    end = datetime.now(UTC)
    db_session.add(AuditLog(
        entity_id=str(item.id), entity_type="work_item", action="status_changed",
        changes='{"old":"x","new":"in_progress"}', created_at=start,
    ))
    db_session.add(AuditLog(
        entity_id=str(item.id), entity_type="work_item", action="status_changed",
        changes='{"old":"in_progress","new":"done"}', created_at=end,
    ))
    await db_session.flush()

    calc = CycleTimeCalculator(db_session)
    first = await calc.backfill_metrics(seed_project.id)
    second = await calc.backfill_metrics(seed_project.id)
    assert first == 1
    assert second == 0  # already measured
