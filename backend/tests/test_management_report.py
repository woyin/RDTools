"""Fixed-record reconciliation for the project management report."""

from datetime import date, datetime, timezone

import httpx
import pytest

from app.models.milestone import Milestone
from app.models.time_log import TimeLog
from app.models.workflow_status import WorkflowStatus
from app.models.work_item import WorkItem, WorkItemLink


async def _client(app_instance):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance), base_url="http://testserver"
    )


@pytest.mark.asyncio
async def test_management_report_reconciles_hours_risks_milestones_and_defects(
    db_session, app_client, seed_project, seed_user
):
    milestone = Milestone(
        project_id=seed_project.id,
        name="September delivery",
        status="in_progress",
        due_date=datetime(2026, 9, 30, tzinfo=timezone.utc),
    )
    verified = WorkflowStatus(
        project_id=seed_project.id,
        key="verified",
        name="已验证",
        category="done",
        position=80,
        is_system=False,
        is_active=True,
    )
    db_session.add_all([milestone, verified])
    await db_session.flush()

    blocker = WorkItem(
        project_id=seed_project.id,
        title="API implementation",
        type="story",
        status="in_progress",
        owner_id=seed_user.id,
        start_date=date(2026, 9, 28),
        due_date=date(2026, 9, 30),
        original_estimate=4,
        remaining_estimate=2,
        story_points=5,
        milestone_id=milestone.id,
        created_at=datetime(2026, 9, 28, tzinfo=timezone.utc),
    )
    overdue_bug = WorkItem(
        project_id=seed_project.id,
        title="Request times out",
        type="bug",
        status="needs_triage",
        owner_id=seed_user.id,
        severity="critical",
        priority="high",
        resolution=None,
        start_date=date(2026, 9, 28),
        due_date=date(2026, 9, 29),
        original_estimate=3,
        remaining_estimate=2,
        milestone_id=milestone.id,
        created_at=datetime(2026, 9, 29, tzinfo=timezone.utc),
    )
    completed_bug = WorkItem(
        project_id=seed_project.id,
        title="Verified retry fix",
        type="bug",
        status="verified",
        owner_id=seed_user.id,
        severity="major",
        priority="medium",
        resolution="fixed",
        due_date=date(2026, 9, 30),
        milestone_id=milestone.id,
        created_at=datetime(2026, 9, 30, tzinfo=timezone.utc),
    )
    db_session.add_all([blocker, overdue_bug, completed_bug])
    await db_session.flush()
    db_session.add_all([
        WorkItemLink(source_id=blocker.id, target_id=overdue_bug.id, link_type="blocks"),
        TimeLog(
            work_item_id=overdue_bug.id,
            user_id=seed_user.id,
            hours=1.25,
            logged_date=date(2026, 9, 29),
            activity_type="development",
        ),
        TimeLog(
            work_item_id=completed_bug.id,
            user_id=seed_user.id,
            hours=0.75,
            logged_date=date(2026, 9, 29),
            activity_type="testing",
        ),
    ])
    await db_session.flush()

    async with await _client(app_client) as client:
        response = await client.get(
            f"/api/v1/reports/projects/{seed_project.id}/management",
            params={
                "date_from": "2026-09-28",
                "date_to": "2026-09-30",
                "as_of": "2026-09-30",
            },
        )
        csv_response = await client.get(
            f"/api/v1/reports/projects/{seed_project.id}/management.csv",
            params={
                "date_from": "2026-09-28",
                "date_to": "2026-09-30",
                "as_of": "2026-09-30",
            },
        )

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["work_hours"]["original_estimate_hours"] == 7
    assert report["work_hours"]["remaining_estimate_hours"] == 4
    assert report["work_hours"]["actual_hours"] == 2
    assert report["work_hours"]["daily_actual"] == [
        {"logged_date": "2026-09-29", "hours": 2, "log_count": 2}
    ]
    assert report["work_hours"]["actual_by_person"][0]["hours"] == 2
    assert report["visibility_complete"] is True
    assert report["overdue_items"][0]["title"] == "Request times out"
    assert report["blocked_items"][0]["blocker_titles"] == ["API implementation"]
    assert report["milestones"] == [{
        "milestone_id": str(milestone.id),
        "name": "September delivery",
        "status": "in_progress",
        "due_date": "2026-09-30",
        "item_count": 3,
        "completed_item_count": 1,
        "open_item_count": 2,
    }]
    assert report["defects"] == {
        "total": 2,
        "by_type": {"bug": 2},
        "by_severity": {"critical": 1, "major": 1},
        "by_resolution": {"fixed": 1, "unspecified": 1},
        "by_status_category": {"done": 1, "todo": 1},
        "by_priority": {"high": 1, "medium": 1},
    }
    assert "工时历史仅由实际工时记录" in " ".join(report["warnings"])

    assert csv_response.status_code == 200, csv_response.text
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "实际工时,2.0" in csv_response.text
    assert "缺陷解决结果" in csv_response.text


@pytest.mark.asyncio
async def test_management_report_rejects_reversed_dates(
    app_client, seed_project
):
    async with await _client(app_client) as client:
        response = await client.get(
            f"/api/v1/reports/projects/{seed_project.id}/management",
            params={"date_from": "2026-10-01", "date_to": "2026-09-30"},
        )
    assert response.status_code == 422
