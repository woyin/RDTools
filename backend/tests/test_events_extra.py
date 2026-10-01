"""Extra coverage tests for app.events (SSE stream endpoint and recent events)."""

import uuid
from datetime import datetime, timedelta

import httpx
import pytest
from starlette.requests import Request

from app.events.service import event_service
from app.models.activity import ActivityLog


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_recent_events_returns_seeded_logs(db_session, app_client, seed_user, seed_project):
    now = datetime.now()
    first = ActivityLog(
        project_id=seed_project.id, user_id=seed_user.id,
        action="create", entity_type="issue", entity_id=uuid.uuid4(),
        entity_title="第一个", created_at=now - timedelta(minutes=5),
    )
    second = ActivityLog(
        project_id=seed_project.id, user_id=seed_user.id,
        action="update", entity_type="issue", entity_id=uuid.uuid4(),
        entity_title="第二个", created_at=now,
    )
    db_session.add_all([first, second])
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/events/projects/{seed_project.id}/recent",
                        params={"limit": 10})
        assert r.status_code == 200
        events = r.json()
        assert len(events) == 2
        # Reversed to oldest-first
        assert events[0]["action"] == "create"
        assert events[1]["action"] == "update"
        assert events[0]["entity_id"] == str(first.entity_id)
        assert events[0]["user_id"] == str(seed_user.id)
        assert events[0]["type"] == "activity"


@pytest.mark.asyncio
async def test_recent_events_supports_system_actor(db_session, app_client, seed_project):
    log = ActivityLog(
        project_id=seed_project.id,
        user_id=None,
        action="automation.status_change",
        entity_type="work_item",
        entity_id=uuid.uuid4(),
        entity_title="自动流转",
        created_at=datetime.now(),
    )
    db_session.add(log)
    await db_session.flush()

    async with await _client(app_client) as client:
        response = await client.get(
            f"/api/v1/events/projects/{seed_project.id}/recent"
        )

    assert response.status_code == 200
    event = next(item for item in response.json() if item["action"] == log.action)
    assert event["user_id"] is None


@pytest.mark.asyncio
async def test_sse_stream_yields_project_events(app_client, seed_project, monkeypatch):
    async def finite_events(*args, **kwargs):
        yield {"id": "1", "type": "ping", "value": 1}
        yield {"id": "2", "type": "disconnect"}

    monkeypatch.setattr(event_service, "subscribe_project_events", finite_events)
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        resp = await c.get(f"/api/v1/events/projects/{pid}/stream")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert '"type": "ping"' in resp.text
    assert '"type": "disconnect"' in resp.text


@pytest.mark.asyncio
async def test_sse_stream_client_disconnect_branch(app_client, seed_project, monkeypatch):
    async def always_disconnected(self):
        return True

    async def finite_events(*args, **kwargs):
        yield {"id": "1", "type": "ping"}

    monkeypatch.setattr(Request, "is_disconnected", always_disconnected)
    monkeypatch.setattr(event_service, "subscribe_project_events", finite_events)
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        resp = await c.get(f"/api/v1/events/projects/{pid}/stream")

    # The route exits its response stream after observing disconnection.
    assert resp.status_code == 200
    assert resp.text == ""
