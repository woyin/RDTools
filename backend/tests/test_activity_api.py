"""Tests for the activity logging module (service + router)."""

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.activity.service import log_activity
from app.models.activity import ActivityLog


@pytest.mark.asyncio
async def test_log_activity_service_with_and_without_optionals(db_session, seed_user, seed_project):
    activity = await log_activity(
        db_session,
        seed_user.id,
        "create",
        "work_item",
        uuid.uuid4(),
        "Some item",
        project_id=seed_project.id,
        details="created item",
    )
    assert isinstance(activity, ActivityLog)
    assert activity.project_id == seed_project.id
    assert activity.details == "created item"

    bare = await log_activity(
        db_session, seed_user.id, "delete", "wiki_page", uuid.uuid4(), "Page"
    )
    assert bare.project_id is None
    assert bare.details is None
    await db_session.commit()


@pytest.mark.asyncio
async def test_list_activities_sorted_and_limited(app_client, db_session, seed_user, seed_project):
    base = datetime.now(timezone.utc)
    for i in range(3):
        activity = await log_activity(
            db_session,
            seed_user.id,
            f"action_{i}",
            "work_item",
            uuid.uuid4(),
            f"Item {i}",
            project_id=seed_project.id,
        )
        activity.created_at = base + timedelta(seconds=i)
    await db_session.commit()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(
            "/api/v1/activities/", params={"project_id": str(seed_project.id)}
        )
        assert resp.status_code == 200
        items = resp.json()
        assert len(items) == 3
        assert items[0]["action"] == "action_2"  # newest first
        assert items[0]["user_name"] == (seed_user.full_name or seed_user.username)

        resp = await client.get(
            "/api/v1/activities/",
            params={"project_id": str(seed_project.id), "limit": 1, "offset": 2},
        )
        assert resp.status_code == 200
        assert [a["action"] for a in resp.json()] == ["action_0"]


@pytest.mark.asyncio
async def test_list_activities_filters_by_project(app_client, db_session, seed_user, seed_project):
    await log_activity(
        db_session, seed_user.id, "create", "issue", uuid.uuid4(), "Other",
        project_id=uuid.uuid4(),
    )
    await db_session.commit()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(
            "/api/v1/activities/", params={"project_id": str(seed_project.id)}
        )
        assert resp.status_code == 200
        assert resp.json() == []


@pytest.mark.asyncio
async def test_list_activities_forbidden_for_non_member(app_client, seed_project):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(
            "/api/v1/activities/", params={"project_id": str(uuid.uuid4())}
        )
        assert resp.status_code == 403


@pytest.mark.asyncio
async def test_list_activities_validates_limit(app_client, seed_project):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(
            "/api/v1/activities/",
            params={"project_id": str(seed_project.id), "limit": 0},
        )
        assert resp.status_code == 422


@pytest.mark.asyncio
async def test_list_activities_filters_by_entity(app_client, db_session, seed_user, seed_project):
    """JR-U01: entity_type/entity_id filters scope history to one entity."""
    shared_entity = uuid.uuid4()
    await log_activity(
        db_session, seed_user.id, "update", "work_item", shared_entity, "Item",
        project_id=seed_project.id,
    )
    await log_activity(
        db_session, seed_user.id, "create", "work_item", uuid.uuid4(), "Other item",
        project_id=seed_project.id,
    )
    await log_activity(
        db_session, seed_user.id, "comment", "work_item", shared_entity, "Item",
        project_id=seed_project.id,
    )
    await db_session.commit()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(
            "/api/v1/activities/",
            params={
                "project_id": str(seed_project.id),
                "entity_type": "work_item",
                "entity_id": str(shared_entity),
            },
        )
        assert resp.status_code == 200
        items = resp.json()
        assert sorted(a["action"] for a in items) == ["comment", "update"]
        assert all(a["entity_id"] == str(shared_entity) for a in items)
