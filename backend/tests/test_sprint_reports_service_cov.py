"""Coverage tests for app/sprint_reports/service.py branches.

Targets: ValueError branches for missing sprints (burndown/burnup/
cumulative flow), cumulative flow built from snapshots, and the fallback
point built from current sprint items (including unknown statuses).
"""

import uuid
from datetime import date, timedelta

import pytest

from app.models.sprint import Sprint, SprintItem
from app.models.sprint_snapshot import SprintSnapshot
from app.models.work_item import WorkItem
from app.sprint_reports.service import SprintReportService


async def _make_sprint(db_session, project_id, **fields):
    sprint = Sprint(project_id=project_id, name="Report Sprint", **fields)
    db_session.add(sprint)
    await db_session.flush()
    await db_session.refresh(sprint)
    return sprint


@pytest.mark.asyncio
async def test_burndown_missing_sprint_raises(db_session):
    svc = SprintReportService(db_session)
    with pytest.raises(ValueError):
        await svc.get_burndown(uuid.uuid4())


@pytest.mark.asyncio
async def test_burnup_missing_sprint_raises(db_session):
    svc = SprintReportService(db_session)
    with pytest.raises(ValueError):
        await svc.get_burnup(uuid.uuid4())


@pytest.mark.asyncio
async def test_cumulative_flow_missing_sprint_raises(db_session):
    svc = SprintReportService(db_session)
    with pytest.raises(ValueError):
        await svc.get_cumulative_flow(uuid.uuid4())


@pytest.mark.asyncio
async def test_cumulative_flow_from_snapshots(db_session, seed_project):
    start = date(2024, 1, 1)
    sprint = await _make_sprint(
        db_session,
        seed_project.id,
        start_date=start,
        end_date=start + timedelta(days=13),
    )
    db_session.add(
        SprintSnapshot(
            sprint_id=sprint.id,
            snapshot_date=start,
            total_items=10,
            completed_items=3,
            total_points=20,
            completed_points=6,
        )
    )
    db_session.add(
        SprintSnapshot(
            sprint_id=sprint.id,
            snapshot_date=start + timedelta(days=1),
            total_items=10,
            completed_items=5,
            total_points=20,
            completed_points=10,
        )
    )
    await db_session.flush()

    svc = SprintReportService(db_session)
    data = await svc.get_cumulative_flow(sprint.id)
    assert len(data.data_points) == 2
    first = data.data_points[0]
    # remaining = 7 -> todo=2, in_progress=2, in_review=3, done=3
    assert (first.todo, first.in_progress, first.in_review, first.done) == (
        2,
        2,
        3,
        3,
    )
    assert data.data_points[1].done == 5


@pytest.mark.asyncio
async def test_cumulative_flow_fallback_from_items(db_session, seed_project):
    sprint = await _make_sprint(db_session, seed_project.id)

    async def _membership(status):
        # JR-M09: buckets derive from the linked work item status.
        wi = WorkItem(
            title=f"wi-{status}",
            project_id=seed_project.id,
            reporter_id=seed_project.owner_id,
            type="task",
            status=status,
        )
        db_session.add(wi)
        await db_session.flush()
        db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=wi.id))

    for status in ("needs_triage", "in_progress", "needs_validation", "done"):
        await _membership(status)
    # Unknown status falls back to the todo bucket.
    await _membership("weird_status")
    await db_session.flush()

    svc = SprintReportService(db_session)
    data = await svc.get_cumulative_flow(sprint.id)
    assert len(data.data_points) == 1
    point = data.data_points[0]
    assert point.date == date.today()
    assert point.todo == 2  # todo + weird_status
    assert point.in_progress == 1
    assert point.in_review == 1
    assert point.done == 1


@pytest.mark.asyncio
async def test_cumulative_flow_empty_when_no_snapshots_no_items(
    db_session, seed_project
):
    sprint = await _make_sprint(db_session, seed_project.id)
    svc = SprintReportService(db_session)
    data = await svc.get_cumulative_flow(sprint.id)
    assert data.data_points == []
