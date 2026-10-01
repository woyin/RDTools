"""JR-U10: durable, commit-ordered project event stream acceptance tests."""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.core.deps import get_current_user
from app.events.project_stream import (
    activity_after_cursor,
    append_project_event,
    encode_cursor,
)
from app.events.service import EventStreamService
from app.main import app
from app.models.project import Project
from app.models.user import User


async def _client(app_instance):
    return AsyncClient(
        transport=ASGITransport(app=app_instance), base_url="http://testserver"
    )


@pytest_asyncio.fixture
async def client(app_client, db_session):
    from app.events.service import event_service

    original_factory = event_service._session_factory
    event_service._session_factory = _SharedSessionFactory(db_session)
    try:
        async with await _client(app_client) as http:
            yield http
    finally:
        event_service._session_factory = original_factory


@pytest_asyncio.fixture
async def outsider(db_session):
    user = User(
        username=f"out-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


class _SharedSessionFactory:
    """Use test's in-memory session without closing it in the subscriber."""

    def __init__(self, session):
        self._session = session

    def __call__(self):
        return self

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


@asynccontextmanager
async def _project_subscription(db_session, project_id, after_cursor=None):
    service = EventStreamService(session_factory=_SharedSessionFactory(db_session))
    agen = service.subscribe_project_events(
        str(project_id), after_cursor=after_cursor, idle_timeout=0.2
    )
    try:
        yield agen
    finally:
        await asyncio.wait_for(agen.aclose(), timeout=2.0)


async def _next_event(agen, timeout=3.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise TimeoutError("no project event within the timeout")
        message = await asyncio.wait_for(agen.__anext__(), timeout=remaining)
        if message is not None:
            return message


@pytest.mark.asyncio
async def test_stream_rejects_user_without_project_access(client, outsider, seed_project):
    """A user who cannot view the project gets 403 before SSE starts."""
    app.dependency_overrides[get_current_user] = lambda: outsider
    try:
        response = await client.get(
            f"/api/v1/events/projects/{seed_project.id}/stream"
        )
        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_replay_uses_strict_project_sequence_with_equal_timestamps(
    db_session, seed_project, seed_user
):
    """A cursor over a timestamp tie resumes once, in sequence order."""
    from datetime import UTC, datetime

    stamp = datetime.now(UTC)
    rows = []
    for index in range(3):
        row = await append_project_event(
            db_session,
            project_id=seed_project.id,
            user_id=seed_user.id,
            action="work_item.create",
            entity_type="work_item",
            entity_id=uuid.uuid4(),
            entity_title=f"同刻事项{index}",
        )
        row.created_at = stamp
        rows.append(row)
    await db_session.commit()

    cursor = encode_cursor(rows[1])
    replayed = await activity_after_cursor(
        db_session, project_id=str(seed_project.id), after_cursor=cursor
    )
    assert [row.id for row in replayed] == [rows[2].id]
    assert [row.project_sequence for row in rows] == [1, 2, 3]


@pytest.mark.asyncio
async def test_reconnect_reads_last_event_id_at_http_seam(
    client, db_session, seed_project, seed_user, monkeypatch
):
    """The route consumes Last-Event-ID and emits SSE id lines after it."""
    from app.events import redis_notify

    async def no_redis(_project_id):
        return None

    monkeypatch.setattr(redis_notify, "subscribe_project_hints", no_redis)
    events = []
    for i in range(2):
        events.append(await append_project_event(
            db_session,
            project_id=seed_project.id,
            user_id=seed_user.id,
            action="work_item.update",
            entity_type="work_item",
            entity_id=uuid.uuid4(),
            entity_title=f"恢复事件{i}",
        ))
        await db_session.flush()
        assert events[-1].project_sequence == i + 1
    await db_session.commit()
    cursor = encode_cursor(events[0])
    await db_session.execute(
        update(Project)
        .where(Project.id == seed_project.id)
        .values(event_sequence=Project.event_sequence + 1)
        .execution_options(synchronize_session=False)
    )
    fresh = await append_project_event(
        db_session,
        project_id=seed_project.id,
        user_id=seed_user.id,
        action="work_item.update",
        entity_type="work_item",
        entity_id=uuid.uuid4(),
        entity_title="断线期间的新事件",
    )
    await db_session.commit()
    # Preserve an explicit sequence gap: cursor must still continue after it.
    assert fresh.project_sequence > events[1].project_sequence

    from app.events.service import event_service

    subscribe = event_service.subscribe_project_events

    async def replay_two_events(*args, **kwargs):
        # ASGITransport buffers until the stream ends; its HTTP timeout does
        # not bound in-process execution. Keep the real replay query and route
        # formatting, but end this test subscription after the expected rows.
        stream = subscribe(*args, **kwargs)
        count = 0
        try:
            async for event in stream:
                yield event
                if event is not None:
                    count += 1
                    if count == 2:
                        return
        finally:
            await stream.aclose()

    monkeypatch.setattr(event_service, "subscribe_project_events", replay_two_events)
    response = await asyncio.wait_for(
        client.get(
            f"/api/v1/events/projects/{seed_project.id}/stream",
            headers={"Last-Event-ID": cursor},
        ),
        timeout=2.0,
    )
    assert response.status_code == 200
    assert f"id: {events[1].project_sequence}" in response.text
    assert f"id: {fresh.project_sequence}" in response.text
    assert "id: 1\n" not in response.text
    assert response.text.index(f"id: {events[1].project_sequence}") < response.text.index(
        f"id: {fresh.project_sequence}"
    )


@pytest.mark.asyncio
async def test_rollback_discards_pending_event_and_sequence(db_session, seed_project, seed_user):
    """A rolled-back event neither publishes nor consumes a sequence."""
    from app.models.activity import ActivityLog

    first = await append_project_event(
        db_session,
        project_id=seed_project.id,
        user_id=seed_user.id,
        action="work_item.create",
        entity_type="work_item",
        entity_id=uuid.uuid4(),
        entity_title="回滚",
    )
    await db_session.rollback()
    assert await activity_after_cursor(
        db_session, project_id=str(seed_project.id), after_cursor=None
    ) == []

    committed = await append_project_event(
        db_session,
        project_id=seed_project.id,
        user_id=seed_user.id,
        action="work_item.create",
        entity_type="work_item",
        entity_id=uuid.uuid4(),
        entity_title="提交",
    )
    await db_session.commit()
    assert committed.project_sequence == 1
    assert first.project_sequence == 1
    assert await db_session.get(ActivityLog, first.id) is None


@pytest.mark.asyncio
async def test_system_event_can_have_no_user_actor(db_session, seed_project):
    """Automation events remain attributed to the system without a fake user."""
    from app.events.project_stream import project_event_message

    event = await append_project_event(
        db_session,
        project_id=seed_project.id,
        user_id=None,
        action="work_item.status_change",
        entity_type="work_item",
        entity_id=uuid.uuid4(),
        entity_title="自动流转",
    )
    await db_session.flush()

    assert event.user_id is None
    assert project_event_message(event)["user_id"] is None


@pytest.mark.asyncio
async def test_stream_owner_passes_project_visibility_gate(
    db_session, seed_project, seed_user
):
    from app.core.permissions import ensure_project_permission
    from app.models.permission import PermissionAction, PermissionResource

    await ensure_project_permission(
        db_session,
        seed_user,
        seed_project.id,
        PermissionResource.projects,
        PermissionAction.view,
    )
