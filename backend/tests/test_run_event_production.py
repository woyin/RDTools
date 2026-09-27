"""Production run services write replayable events before notifying clients."""

from __future__ import annotations

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.ai.agents.service as agent_service_module
from app.ai.agents.service import AgentService
from app.ai.providers.base import AIProvider
from app.core.database import Base, get_db
from app.core.deps import get_current_user
from app.events.service import event_service
from app.events import redis_notify
from app.main import app
from app.execution.events_stream import (
    append_run_event, commit_and_publish_run_events, events_after_seq,
)


class _FinalProvider(AIProvider):
    async def chat_completion(self, messages, **kwargs) -> str:
        return json.dumps({
            "thought": "finished",
            "action": None,
            "final": True,
            "answer": "event-backed answer",
        })

    async def stream_completion(self, messages, **kwargs):
        yield ""


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_agent_service_emits_cursor_events_for_real_run(
    db_session, seed_user, seed_project, monkeypatch,
):
    messages = []
    redis_hints = []

    async def capture(channel, message):
        messages.append((channel, message))

    async def capture_hint(run_id, *, seq):
        durable = await events_after_seq(db_session, run_id=run_id, after_seq=seq - 1)
        assert durable and durable[-1].seq == seq
        redis_hints.append((run_id, seq))

    monkeypatch.setattr(agent_service_module, "_get_provider", lambda: _FinalProvider())
    monkeypatch.setattr(event_service, "broadcast", capture)
    monkeypatch.setattr(redis_notify, "notify_run_event", capture_hint)

    run = await AgentService(db_session).start_run(
        user=seed_user,
        goal="answer the project question",
        project_id=seed_project.id,
        max_steps=2,
    )
    await db_session.commit()

    events = await events_after_seq(db_session, run_id=run.id)
    assert [event.seq for event in events] == [1, 2, 3]
    assert [event.type for event in events] == ["started", "step", "done"]
    assert all(event.attempt == 1 for event in events)
    assert [message["seq"] for channel, message in messages if channel == str(run.id)] == [1, 2, 3]
    assert redis_hints == [(run.id, 1), (run.id, 2), (run.id, 3)]
    assert all(message["run_id"] == str(run.id) for _, message in messages)
    assert run.status == "completed"


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_rolled_back_run_event_is_never_published(db_session, monkeypatch):
    messages = []

    async def capture(channel, message):
        messages.append((channel, message))

    monkeypatch.setattr(event_service, "broadcast", capture)
    run_id = uuid.uuid4()
    await append_run_event(
        db_session, run_id=run_id, type="started", payload={"status": "running"},
    )
    await db_session.rollback()

    await commit_and_publish_run_events(db_session)
    assert await events_after_seq(db_session, run_id=run_id) == []
    assert messages == []


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_agent_service_run_replays_through_api_after_session_closes(
    tmp_path, monkeypatch,
):
    from app.models.project import Project
    from app.models.user import User

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'run-events.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    owner = User(
        username=f"event-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    monkeypatch.setattr(agent_service_module, "_get_provider", lambda: _FinalProvider())
    try:
        async with session_factory() as db:
            db.add(owner)
            await db.flush()
            project = Project(
                name="Durable event replay",
                key=f"ER{uuid.uuid4().hex[:6].upper()}",
                owner_id=owner.id,
            )
            db.add(project)
            await db.flush()
            run = await AgentService(db).start_run(
                user=owner, goal="write replayable events", project_id=project.id,
            )
            run_id = run.id

        async def override_db():
            async with session_factory() as db:
                yield db

        async def override_user():
            return owner

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            response = await client.get(
                f"/api/v1/events/runs/{run_id}/replay", params={"after_seq": 1},
            )
        assert response.status_code == 200
        body = response.json()
        assert [event["seq"] for event in body["events"]] == [2, 3]
        assert [event["type"] for event in body["events"]] == ["step", "done"]
        assert body["last_seq"] == 3
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        await engine.dispose()
