"""Pagination and stable feed bounds for high-growth tables."""

import uuid

import httpx
import pytest

from app.activity.service import log_activity
from app.models.notification import Notification


async def _client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    )


@pytest.mark.asyncio
async def test_activity_feed_limit_and_offset(
    db_session, app_client, seed_project, seed_user
):
    for index in range(3):
        await log_activity(
            db_session,
            seed_user.id,
            "update",
            "project",
            seed_project.id,
            f"Activity {index}",
            project_id=seed_project.id,
        )
    await db_session.flush()
    async with await _client(app_client) as client:
        first = await client.get(
            "/api/v1/activities/",
            params={"project_id": str(seed_project.id), "limit": 2, "offset": 0},
        )
        second = await client.get(
            "/api/v1/activities/",
            params={"project_id": str(seed_project.id), "limit": 2, "offset": 2},
        )
    assert first.status_code == second.status_code == 200
    assert len(first.json()) == 2
    assert len(second.json()) == 1
    assert {item["id"] for item in first.json()}.isdisjoint(
        {item["id"] for item in second.json()}
    )


@pytest.mark.asyncio
async def test_notification_feed_limit_offset_and_bound(
    db_session, app_client, seed_project
):
    for index in range(3):
        db_session.add(Notification(
            project_id=seed_project.id,
            title=f"Notification {index}",
            message="message",
        ))
    await db_session.flush()
    async with await _client(app_client) as client:
        page = await client.get(
            "/api/v1/notifications/",
            params={"project_id": str(seed_project.id), "limit": 1, "offset": 1},
        )
        invalid = await client.get(
            "/api/v1/notifications/",
            params={"project_id": str(seed_project.id), "limit": 201},
        )
    assert page.status_code == 200
    assert len(page.json()) == 1
    assert invalid.status_code == 422


def test_feed_composite_indexes_registered():
    from app.models.activity import ActivityLog
    from app.models.coding_agent_run import CodingAgentRun
    from app.models.integration import IntegrationEvent

    indexes = {
        index.name
        for table in (ActivityLog.__table__, CodingAgentRun.__table__, IntegrationEvent.__table__)
        for index in table.indexes
    }
    assert {
        "ix_activity_logs_project_created",
        "ix_coding_agent_runs_project_created",
        "ix_coding_agent_runs_user_created",
        "ix_integration_events_integration_created",
    } <= indexes
