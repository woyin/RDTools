"""Extra coverage tests for app.events (SSE stream endpoint and recent events)."""

import asyncio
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


async def _wait_for_subscriber(pid: str, timeout: float = 5.0):
    for _ in range(int(timeout / 0.01)):
        if event_service._subscribers.get(pid):
            return
        await asyncio.sleep(0.01)
    raise AssertionError("SSE subscriber never registered")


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
async def test_sse_stream_yields_broadcast_events(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        task = asyncio.create_task(
            c.get(f"/api/v1/events/projects/{pid}/stream"))
        await _wait_for_subscriber(pid)

        await event_service.broadcast(pid, {"type": "ping", "value": 1})
        # A "disconnect"-type event terminates the subscription generator.
        await event_service.broadcast(pid, {"type": "disconnect"})

        resp = await task
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert '"type": "ping"' in resp.text
    assert '"type": "disconnect"' in resp.text
    assert pid not in event_service._subscribers


@pytest.mark.asyncio
async def test_sse_stream_client_disconnect_branch(app_client, seed_project, monkeypatch):
    async def always_disconnected(self):
        return True

    monkeypatch.setattr(Request, "is_disconnected", always_disconnected)
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        task = asyncio.create_task(
            c.get(f"/api/v1/events/projects/{pid}/stream"))
        await _wait_for_subscriber(pid)

        await event_service.broadcast(pid, {"type": "ping"})
        resp = await task

    # Generator detected disconnect, broadcast {"type": "disconnect"} and broke
    # before yielding anything.
    assert resp.status_code == 200
    assert resp.text == ""
    assert pid not in event_service._subscribers
