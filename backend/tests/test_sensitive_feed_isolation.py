"""Project and recipient isolation for activity, notifications, and dashboards."""

import json
import uuid

import httpx
import pytest

from app.activity.service import log_activity
from app.core.deps import get_current_user
from app.models.notification import Notification
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    )


@pytest.mark.asyncio
async def test_non_member_cannot_read_project_activity(db_session, app_client, seed_project, seed_user):
    await log_activity(
        db_session, seed_user.id, "update", "project", seed_project.id,
        "Private activity", project_id=seed_project.id,
    )
    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add(outsider)
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider
    async with await _client(app_client) as c:
        response = await c.get(
            "/api/v1/activities/", params={"project_id": str(seed_project.id)}
        )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_notification_feed_hides_other_users_targeted_messages(
    db_session, app_client, seed_project, seed_user
):
    other = User(
        username=f"other-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add_all([
        Notification(project_id=seed_project.id, recipient_id=seed_user.id, title="Mine", message="mine"),
        Notification(project_id=seed_project.id, recipient_id=other.id, title="Other", message="secret"),
        Notification(project_id=seed_project.id, recipient_id=None, title="Broadcast", message="all"),
    ])
    await db_session.flush()
    async with await _client(app_client) as c:
        response = await c.get(
            "/api/v1/notifications/", params={"project_id": str(seed_project.id)}
        )
    assert response.status_code == 200
    assert {item["title"] for item in response.json()} == {"Mine", "Broadcast"}


@pytest.mark.asyncio
async def test_widget_config_cannot_query_another_project(
    db_session, app_client, seed_project, seed_user
):
    other_project = Project(
        name="Other owned project",
        key=f"O{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(other_project)
    await db_session.flush()
    db_session.add_all([
        WorkItem(project_id=seed_project.id, title="Visible", reporter_id=seed_user.id),
        WorkItem(project_id=other_project.id, title="Hidden", reporter_id=seed_user.id),
    ])
    await db_session.flush()

    async with await _client(app_client) as c:
        dashboard = await c.post("/api/v1/dashboards/", json={
            "name": "Scoped", "project_id": str(seed_project.id),
        })
        dashboard_id = dashboard.json()["id"]
        widget = await c.post(f"/api/v1/dashboards/{dashboard_id}/widgets", json={
            "widget_type": "chart_number",
            "title": "Count",
            "config": json.dumps({"project_id": str(other_project.id)}),
        })
        response = await c.get(
            f"/api/v1/dashboards/{dashboard_id}/widgets/{widget.json()['id']}/data"
        )
    assert response.status_code == 200
    assert response.json()["data"]["value"] == 1
