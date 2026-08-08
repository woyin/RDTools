"""Tests for cycle time and lead time calculators."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.metrics.cycle_time import CycleTimeCalculator
from app.metrics.lead_time import LeadTimeCalculator
from app.models.audit_log import AuditLog
from app.models.work_item import WorkItem


def _log(entity_id, created_at, new_value):
    return AuditLog(
        entity_id=str(entity_id),
        entity_type="work_item",
        action="status_changed",
        changes=f'{{"old": "new", "new": "{new_value}"}}',
        created_at=created_at,
    )


class TestCycleFromLogs:
    def test_no_logs_returns_none(self):
        assert CycleTimeCalculator._cycle_from_logs([]) is None

    def test_missing_start_returns_none(self):
        logs = [_log(uuid.uuid4(), datetime.now(UTC), "done")]
        assert CycleTimeCalculator._cycle_from_logs(logs) is None

    def test_computes_hours_from_in_progress_to_done(self):
        start = datetime.now(UTC) - timedelta(hours=4)
        end = datetime.now(UTC)
        logs = [
            _log(uuid.uuid4(), start, "in_progress"),
            _log(uuid.uuid4(), end, "done"),
        ]
        result = CycleTimeCalculator._cycle_from_logs(logs)
        assert result is not None
        assert abs(result - 4.0) < 0.01

    def test_handles_string_changes_json(self):
        start = datetime.now(UTC) - timedelta(hours=1)
        end = datetime.now(UTC)
        log = AuditLog(
            entity_id="abc",
            entity_type="work_item",
            action="status_changed",
            changes='{"old": "todo", "new_value": "in_progress"}',
            created_at=start,
        )
        log2 = AuditLog(
            entity_id="abc",
            entity_type="work_item",
            action="status_changed",
            changes='{"old": "in_progress", "new": "done"}',
            created_at=end,
        )
        result = CycleTimeCalculator._cycle_from_logs([log, log2])
        assert result is not None
        assert abs(result - 1.0) < 0.01

    def test_invalid_json_is_skipped(self):
        log = AuditLog(
            entity_id="x", entity_type="work_item", action="status_changed",
            changes="not-json", created_at=datetime.now(UTC),
        )
        assert CycleTimeCalculator._cycle_from_logs([log]) is None


@pytest.mark.asyncio
async def test_lead_time_calculate_for_work_item(db_session, seed_project):
    now = datetime.now(UTC)
    item = WorkItem(
        id=uuid.uuid4(), project_id=seed_project.id, title="t", type="task",
        status="done", created_at=now - timedelta(hours=10), updated_at=now,
    )
    db_session.add(item)
    await db_session.flush()

    calc = LeadTimeCalculator(db_session)
    result = await calc.calculate_for_work_item(item.id)
    assert result is not None
    assert abs(result - 10.0) < 0.01


@pytest.mark.asyncio
async def test_lead_time_returns_none_for_open_item(db_session, seed_project):
    item = WorkItem(
        id=uuid.uuid4(), project_id=seed_project.id, title="t", type="task",
        status="in_progress", created_at=datetime.now(UTC) - timedelta(hours=1),
        updated_at=datetime.now(UTC),
    )
    db_session.add(item)
    await db_session.flush()

    calc = LeadTimeCalculator(db_session)
    assert await calc.calculate_for_work_item(item.id) is None


@pytest.mark.asyncio
async def test_cycle_time_calculate_for_work_item(db_session, seed_project):
    item = WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="t", type="task", status="done")
    db_session.add(item)
    await db_session.flush()

    start = datetime.now(UTC) - timedelta(hours=3)
    end = datetime.now(UTC)
    db_session.add(_log(item.id, start, "in_progress"))
    db_session.add(_log(item.id, end, "done"))
    await db_session.flush()

    calc = CycleTimeCalculator(db_session)
    result = await calc.calculate_for_work_item(item.id)
    assert result is not None
    assert abs(result - 3.0) < 0.01
