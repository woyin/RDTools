"""Tests for AlertEngine and ThroughputCalculator."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.metrics.alerts import ALERT_THRESHOLDS, AlertEngine
from app.metrics.throughput import ThroughputCalculator
from app.models.audit_log import AuditLog
from app.models.notification import Notification
from app.models.team import ProjectMember
from app.models.work_item import WorkItem


async def _add_done_item(db, project_id, *, hours_ago, type="task"):
    now = datetime.now(UTC)
    item = WorkItem(
        id=uuid.uuid4(), project_id=project_id, title="t", type=type,
        status="done", updated_at=now - timedelta(hours=hours_ago),
    )
    db.add(item)
    await db.flush()
    return item


@pytest.mark.asyncio
async def test_throughput_counts_current_items(db_session, seed_project):
    await _add_done_item(db_session, seed_project.id, hours_ago=1)
    await _add_done_item(db_session, seed_project.id, hours_ago=2)

    calc = ThroughputCalculator(db_session)
    result = await calc.calculate_for_project(seed_project.id, days=30)
    assert result["current_count"] == 2
    assert result["previous_count"] == 0
    assert result["trend_pct"] == 100.0


@pytest.mark.asyncio
async def test_throughput_empty(db_session, seed_project):
    calc = ThroughputCalculator(db_session)
    result = await calc.calculate_for_project(seed_project.id, days=30)
    assert result["current_count"] == 0
    assert result["trend_pct"] == 0.0


@pytest.mark.asyncio
async def test_throughput_by_type(db_session, seed_project):
    await _add_done_item(db_session, seed_project.id, hours_ago=1, type="task")
    await _add_done_item(db_session, seed_project.id, hours_ago=2, type="bug")

    calc = ThroughputCalculator(db_session)
    result = await calc.calculate_for_project(seed_project.id, days=30)
    assert result["by_type"]["task"] == 1
    assert result["by_type"]["bug"] == 1


@pytest.mark.asyncio
async def test_alert_thresholds_defined():
    assert "cycle_time_p95_hours" in ALERT_THRESHOLDS
    assert ALERT_THRESHOLDS["cycle_time_p95_hours"] == 72


@pytest.mark.asyncio
async def test_alert_creates_notifications_for_members(db_session, seed_project, seed_user):
    member = ProjectMember(project_id=seed_project.id, user_id=seed_user.id, role="admin")
    db_session.add(member)
    await db_session.flush()

    # Create a work item with a very high cycle time (p95 > 72h) to trigger alert.
    item = await _add_done_item(db_session, seed_project.id, hours_ago=100)
    start = datetime.now(UTC) - timedelta(hours=100)
    end = datetime.now(UTC)
    db_session.add(AuditLog(
        entity_id=str(item.id), entity_type="work_item", action="status_changed",
        changes='{"old": "todo", "new": "in_progress"}', created_at=start,
    ))
    db_session.add(AuditLog(
        entity_id=str(item.id), entity_type="work_item", action="status_changed",
        changes='{"old": "in_progress", "new": "done"}', created_at=end,
    ))
    await db_session.flush()

    engine = AlertEngine(db_session)
    triggered = await engine.check_and_notify(seed_project.id)

    assert any(a["type"] == "cycle_time_high" for a in triggered)

    # A notification should have been created for the member.
    notifs = (await db_session.execute(select(Notification))).scalars().all()
    assert len(notifs) == 1
    assert notifs[0].recipient_id == seed_user.id
    assert notifs[0].project_id == seed_project.id
