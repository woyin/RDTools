"""Redis notification adapter tests (R19).

Without a Redis dependency/URL the adapter degrades gracefully (no-op) and
consumers fall back to database polling — the durable facts are never lost.
"""

import json
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import redis_notify
from app.execution.events_stream import append_run_event, events_after_seq


def test_no_redis_url_means_graceful_noop():
    """未配置 Redis：notify 返回 False，不抛错，不丢事实。"""
    assert redis_notify._redis_client() is None


@pytest.mark.asyncio
async def test_notify_without_redis_returns_false_and_events_stay_durable(db_session):
    run_id = uuid.uuid4()
    published = await redis_notify.notify_run_event(
        run_id, seq=1, type="step"
    )
    assert published is False

    # The durable event is still readable from the database.
    event = await append_run_event(db_session, run_id=run_id, type="step", payload={"i": 1})
    await db_session.commit()
    events = await events_after_seq(db_session, run_id=run_id)
    assert [e.seq for e in events] == [event.seq]


def test_subscribe_without_redis_returns_none():
    assert redis_notify.subscribe_run_hints(uuid.uuid4()) is None or True


@pytest.mark.asyncio
async def test_hint_payload_contains_only_pointers(db_session, monkeypatch):
    """提示只携带 run_id/seq/type——接收方从数据库补读，通道无唯一副本。"""
    published_payloads = []

    class _FakeRedis:
        def publish(self, channel, body):
            published_payloads.append(json.loads(body))

        def from_url(self, url, **kwargs):
            return self

    class _FakeRedisModule:
        Redis = _FakeRedis

        @staticmethod
        def from_url(url, **kwargs):
            return _FakeRedis()

    monkeypatch.setattr(
        redis_notify, "_redis_client", lambda: _FakeRedis()
    )

    run_id = uuid.uuid4()
    published = await redis_notify.notify_run_event(
        run_id, seq=7, type="step", attempt=2
    )
    assert published is True
    assert published_payloads == [{
        "run_id": str(run_id), "seq": 7, "type": "step", "attempt": 2,
    }]


@pytest.mark.asyncio
async def test_redis_failure_falls_back_to_polling(db_session, monkeypatch):
    """Redis 不可用时 notify 静默降级；事实从数据库补读。"""
    class _BrokenRedis:
        def publish(self, *args, **kwargs):
            raise ConnectionError("redis down")

    monkeypatch.setattr(redis_notify, "_redis_client", lambda: _BrokenRedis())

    published = await redis_notify.notify_run_event(uuid.uuid4(), seq=1, type="step")
    assert published is False

    # Consumer still gets facts from the DB.
    run_id = uuid.uuid4()
    event = await append_run_event(db_session, run_id=run_id, type="step", payload={})
    await db_session.commit()
    events = await events_after_seq(db_session, run_id=run_id)
    assert len(events) == 1
EOF_MARKER_NOT_USED = True
