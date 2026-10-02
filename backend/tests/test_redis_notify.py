"""Redis transports cursor hints only; RunEvent rows remain durable truth."""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import os
import uuid
from types import SimpleNamespace

import pytest

from app.events import redis_notify
from app.events.service import EventStreamService
from app.execution.events_stream import (
    append_run_event,
    commit_and_publish_run_events,
    events_after_seq,
)


def _receive_redis_hint_in_process(redis_url: str, run_id: str, messages) -> None:
    """Subscribe in a fresh process to prove Redis is the shared transport."""
    async def receive() -> None:
        os.environ["RDTOOLS_EVENTS__REDIS_URL"] = redis_url
        from app.core.config import get_settings

        get_settings.cache_clear()
        pubsub = await redis_notify.subscribe_run_hints(uuid.UUID(run_id))
        messages.put(("ready", pubsub is not None))
        if pubsub is None:
            return
        try:
            hint = await redis_notify.wait_for_run_hint(
                pubsub, run_id=uuid.UUID(run_id), timeout=5
            )
            messages.put(("hint", hint))
        finally:
            await redis_notify.close_run_hints(pubsub)
            await redis_notify.close_redis_notify()

    asyncio.run(receive())


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


class _SessionFactory:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return _SessionContext(self.session)


def test_no_redis_url_means_graceful_noop(monkeypatch):
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: SimpleNamespace(events=SimpleNamespace(redis_url="")),
    )
    assert redis_notify._redis_client() is None


@pytest.mark.asyncio
async def test_committed_event_stays_replayable_without_redis(db_session, monkeypatch):
    monkeypatch.setattr(redis_notify, "_redis_client", lambda: None)
    run_id = uuid.uuid4()
    event = await append_run_event(db_session, run_id=run_id, type="step", payload={"i": 1})
    await commit_and_publish_run_events(db_session)
    events = await events_after_seq(db_session, run_id=run_id)
    assert [row.seq for row in events] == [event.seq]


@pytest.mark.asyncio
async def test_hint_contains_only_run_id_and_sequence(monkeypatch):
    published = []

    class _FakeRedis:
        async def publish(self, channel, body):
            published.append((channel, json.loads(body)))
            return 1

    monkeypatch.setattr(redis_notify, "_redis_client", lambda: _FakeRedis())
    run_id = uuid.uuid4()
    assert await redis_notify.notify_run_event(run_id, seq=7) is True
    assert published == [(
        f"{redis_notify.CHANNEL_PREFIX}{run_id}",
        {"run_id": str(run_id), "seq": 7},
    )]


@pytest.mark.asyncio
async def test_subscribe_uses_run_channel_and_closes_connection(monkeypatch):
    class _FakePubSub:
        def __init__(self):
            self.channel = None
            self.closed = False

        async def subscribe(self, channel):
            self.channel = channel

        async def get_message(self, **_kwargs):
            return {"type": "subscribe", "channel": self.channel, "data": 1}

        async def aclose(self):
            self.closed = True

    class _FakeRedis:
        def __init__(self):
            self.pubsub_instance = _FakePubSub()

        def pubsub(self, **_kwargs):
            return self.pubsub_instance

    client = _FakeRedis()
    monkeypatch.setattr(redis_notify, "_redis_client", lambda: client)
    run_id = uuid.uuid4()
    pubsub = await redis_notify.subscribe_run_hints(run_id)
    assert pubsub is client.pubsub_instance
    assert pubsub is not None
    assert pubsub.channel == f"{redis_notify.CHANNEL_PREFIX}{run_id}"
    await redis_notify.close_run_hints(pubsub)
    assert pubsub.closed is True


@pytest.mark.asyncio
async def test_hint_reader_validates_pointer_and_ignores_bad_message():
    run_id = uuid.uuid4()

    class _FakePubSub:
        def __init__(self, message):
            self.message = message

        async def get_message(self, **_kwargs):
            return self.message

    valid = _FakePubSub({
        "type": "message",
        "data": json.dumps({"run_id": str(run_id), "seq": 5}),
    })
    invalid = _FakePubSub({"type": "message", "data": "{broken"})
    assert await redis_notify.wait_for_run_hint(valid, run_id=run_id, timeout=0.01) is True
    assert await redis_notify.wait_for_run_hint(invalid, run_id=run_id, timeout=0.01) is False


@pytest.mark.asyncio
async def test_redis_publish_failure_does_not_discard_durable_event(db_session, monkeypatch):
    class _BrokenRedis:
        async def publish(self, *_args, **_kwargs):
            raise ConnectionError("redis down")

    monkeypatch.setattr(redis_notify, "_redis_client", lambda: _BrokenRedis())
    run_id = uuid.uuid4()
    event = await append_run_event(db_session, run_id=run_id, type="step", payload={})
    await commit_and_publish_run_events(db_session)
    assert await events_after_seq(db_session, run_id=run_id) == [event]


@pytest.mark.asyncio
async def test_subscriber_replays_durable_rows_when_redis_is_disabled(db_session, monkeypatch):
    monkeypatch.setattr(redis_notify, "_redis_client", lambda: None)
    run_id = uuid.uuid4()
    await append_run_event(db_session, run_id=run_id, type="step", payload={"index": 1})
    await append_run_event(db_session, run_id=run_id, type="done", payload={"status": "completed"})
    await db_session.commit()

    service = EventStreamService(
        session_factory=_SessionFactory(db_session), run_event_poll_seconds=0.01
    )
    messages = [
        message async for message in service.subscribe_run_events(run_id, after_seq=0)
    ]
    assert [message["seq"] for message in messages] == [1, 2]
    assert [message["type"] for message in messages] == ["step", "done"]


@pytest.mark.asyncio
async def test_subscriber_closes_for_terminal_legacy_run_without_events(
    db_session, seed_user, seed_project, monkeypatch
):
    from app.models.agent_run import AgentRun

    monkeypatch.setattr(redis_notify, "_redis_client", lambda: None)
    run = AgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        goal="legacy terminal run",
        status="completed",
    )
    db_session.add(run)
    await db_session.commit()
    service = EventStreamService(session_factory=_SessionFactory(db_session))

    messages = [message async for message in service.subscribe_run_events(run.id)]
    assert messages == []


@pytest.mark.asyncio
async def test_subscriber_falls_back_to_database_after_redis_disconnect(
    db_session, monkeypatch
):
    run_id = uuid.uuid4()
    reader_waiting = asyncio.Event()
    writer_committed = asyncio.Event()

    class _FakePubSub:
        closed = False

        async def aclose(self):
            self.closed = True

    pubsub = _FakePubSub()
    monkeypatch.setattr(redis_notify, "subscribe_run_hints", lambda _run_id: _async_value(pubsub))
    async def disconnect_after_writer_commits(*_args, **_kwargs):
        # The fixture factory shares one session. Hold the reader outside its
        # DB context while the writer commits, then simulate Redis disconnect.
        reader_waiting.set()
        await writer_committed.wait()
        return None

    monkeypatch.setattr(redis_notify, "wait_for_run_hint", disconnect_after_writer_commits)
    service = EventStreamService(
        session_factory=_SessionFactory(db_session),
        run_event_poll_seconds=0.01,
        redis_wait_seconds=0.01,
    )
    stream = service.subscribe_run_events(run_id)
    waiting = asyncio.create_task(anext(stream))
    await asyncio.wait_for(reader_waiting.wait(), timeout=1)
    event = await append_run_event(db_session, run_id=run_id, type="step", payload={"i": 1})
    await db_session.commit()
    writer_committed.set()

    message = await asyncio.wait_for(waiting, timeout=1)
    assert message["seq"] == event.seq
    assert message["type"] == "step"
    await stream.aclose()
    assert pubsub.closed is True


async def _async_value(value):
    return value


async def _none_value():
    return None


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_redis_hint_wakes_a_separate_event_service_instance(
    db_session, monkeypatch
):
    redis_url = os.environ.get("RDTOOLS_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("RDTOOLS_TEST_REDIS_URL is not set")
    from app.core.config import get_settings

    monkeypatch.setenv("RDTOOLS_EVENTS__REDIS_URL", redis_url)
    get_settings.cache_clear()
    run_id = uuid.uuid4()
    service = EventStreamService(
        session_factory=_SessionFactory(db_session),
        run_event_poll_seconds=0.05,
        redis_wait_seconds=0.1,
    )
    stream = service.subscribe_run_events(run_id)
    waiting = asyncio.create_task(anext(stream))
    try:
        await asyncio.sleep(0.15)  # let the independent subscriber register
        await append_run_event(db_session, run_id=run_id, type="step", payload={"i": 4})
        await commit_and_publish_run_events(db_session)
        message = await asyncio.wait_for(waiting, timeout=2)
        assert message["seq"] == 1
        assert message["type"] == "step"
        assert message["payload"] == {"i": 4}
    finally:
        await stream.aclose()
        await redis_notify.close_redis_notify()
        get_settings.cache_clear()


@pytest.mark.ai_native_event
def test_redis_hint_crosses_process_boundary(monkeypatch):
    redis_url = os.environ.get("RDTOOLS_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("RDTOOLS_TEST_REDIS_URL is not set")
    from app.core.config import get_settings

    monkeypatch.setenv("RDTOOLS_EVENTS__REDIS_URL", redis_url)
    get_settings.cache_clear()
    run_id = uuid.uuid4()
    context = multiprocessing.get_context("spawn")
    messages = context.Queue()
    subscriber = context.Process(
        target=_receive_redis_hint_in_process,
        args=(redis_url, str(run_id), messages),
    )
    subscriber.start()
    try:
        assert messages.get(timeout=8) == ("ready", True)
        assert asyncio.run(redis_notify.notify_run_event(run_id, seq=1)) is True
        assert messages.get(timeout=8) == ("hint", True)
        subscriber.join(timeout=5)
        assert subscriber.exitcode == 0
    finally:
        if subscriber.is_alive():
            subscriber.terminate()
            subscriber.join(timeout=5)
        messages.close()
        asyncio.run(redis_notify.close_redis_notify())
        get_settings.cache_clear()
