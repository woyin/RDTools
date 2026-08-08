"""Tests for WIP status and bottleneck detection."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.metrics.wip import DEFAULT_WIP_LIMITS, WIPCalculator
from app.models.work_item import WorkItem


async def _add_item(db, project_id, *, status, updated_at=None, title="t"):
    item = WorkItem(
        id=uuid.uuid4(), project_id=project_id, title=title, type="task",
        status=status, updated_at=updated_at or datetime.now(UTC),
    )
    db.add(item)
    await db.flush()
    return item


@pytest.mark.asyncio
async def test_wip_status_groups_by_status(db_session, seed_project):
    await _add_item(db_session, seed_project.id, status="in_progress")
    await _add_item(db_session, seed_project.id, status="in_progress")
    await _add_item(db_session, seed_project.id, status="needs_review")

    calc = WIPCalculator(db_session)
    result = await calc.get_wip_status(seed_project.id)
    assert result["total"] == 3
    assert result["statuses"]["in_progress"]["count"] == 2
    assert result["statuses"]["needs_review"]["count"] == 1


@pytest.mark.asyncio
async def test_wip_over_limit_flag(db_session, seed_project):
    # in_progress limit is 10; create 11 to exceed it.
    for _ in range(11):
        await _add_item(db_session, seed_project.id, status="in_progress")

    calc = WIPCalculator(db_session)
    result = await calc.get_wip_status(seed_project.id)
    assert result["statuses"]["in_progress"]["over_limit"] is True


@pytest.mark.asyncio
async def test_wip_under_limit_flag(db_session, seed_project):
    await _add_item(db_session, seed_project.id, status="in_progress")

    calc = WIPCalculator(db_session)
    result = await calc.get_wip_status(seed_project.id)
    assert result["statuses"]["in_progress"]["over_limit"] is False


@pytest.mark.asyncio
async def test_detect_bottlenecks_finds_stuck_items(db_session, seed_project):
    old = datetime.now(UTC) - timedelta(days=10)
    await _add_item(db_session, seed_project.id, status="in_progress", updated_at=old)
    # Fresh item is not stuck
    await _add_item(db_session, seed_project.id, status="in_progress", updated_at=datetime.now(UTC))

    calc = WIPCalculator(db_session)
    result = await calc.detect_bottlenecks(seed_project.id)
    assert result["total_stuck"] == 1
    assert result["bottlenecks"][0]["status"] == "in_progress"


@pytest.mark.asyncio
async def test_detect_bottlenecks_no_stuck(db_session, seed_project):
    await _add_item(db_session, seed_project.id, status="in_progress", updated_at=datetime.now(UTC))

    calc = WIPCalculator(db_session)
    result = await calc.detect_bottlenecks(seed_project.id)
    assert result["total_stuck"] == 0
    assert result["bottlenecks"] == []


def test_default_limits_defined():
    assert DEFAULT_WIP_LIMITS["in_progress"] == 10
