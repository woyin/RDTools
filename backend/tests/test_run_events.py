"""Durable run event stream tests (R14)."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.events_stream import (
    append_run_event,
    events_after_seq,
    sanitize_payload,
)
from app.models.run_event import RunEvent


async def _run_id(db: AsyncSession) -> uuid.UUID:
    from app.models.project import Project
    from app.models.user import User

    owner = User(
        username=f"ev-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"EV-{uuid.uuid4().hex[:6]}",
        key=f"E{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    run_id = uuid.uuid4()  # events reference the run, not an FK row
    return run_id


@pytest.mark.asyncio
async def test_events_get_monotonic_seq(db_session):
    run_id = await _run_id(db_session)
    e1 = await append_run_event(db_session, run_id=run_id, type="step", payload={"index": 0})
    e2 = await append_run_event(db_session, run_id=run_id, type="step", payload={"index": 1})
    await db_session.commit()
    assert e2.seq == e1.seq + 1


@pytest.mark.asyncio
async def test_replay_after_seq_keyset_dedupes(db_session):
    run_id = await _run_id(db_session)
    for index in range(5):
        await append_run_event(db_session, run_id=run_id, type="step", payload={"index": index})
    await db_session.commit()

    page1 = await events_after_seq(db_session, run_id=run_id, after_seq=0, limit=2)
    assert [e.seq for e in page1] == [1, 2]

    # Re-consuming the same page yields the same events (dedupe by seq).
    page1_again = await events_after_seq(db_session, run_id=run_id, after_seq=0, limit=2)
    assert [e.seq for e in page1_again] == [e.seq for e in page1]

    page2 = await events_after_seq(db_session, run_id=run_id, after_seq=page1[-1].seq)
    assert [e.seq for e in page2] == [3, 4, 5]


@pytest.mark.asyncio
async def test_events_are_scoped_per_run(db_session):
    run_a = await _run_id(db_session)
    run_b = await _run_id(db_session)
    await append_run_event(db_session, run_id=run_a, type="step", payload={})
    await append_run_event(db_session, run_id=run_b, type="step", payload={})
    await db_session.commit()

    events_a = await events_after_seq(db_session, run_id=run_a)
    assert len(events_a) == 1
    assert events_a[0].seq == 1  # per-run counter, not global


@pytest.mark.asyncio
async def test_sensitive_payload_keys_stripped(db_session):
    run_id = await _run_id(db_session)
    event = await append_run_event(
        db_session, run_id=run_id, type="step",
        payload={"tool": "open_pr", "token": "sk-secret", "api_key": "k"},
    )
    await db_session.commit()
    assert "token" not in event.payload
    assert "api_key" not in event.payload
    assert event.payload["tool"] == "open_pr"


def test_sanitize_payload_filters_known_keys():
    cleaned = sanitize_payload({"ok": 1, "password": "x", "lease_token": "t"})
    assert cleaned == {"ok": 1}


@pytest.mark.asyncio
async def test_unique_seq_constraint_on_duplicate_append(db_session):
    """同 run 并发分配 seq 有唯一约束兜底。"""
    from sqlalchemy.exc import IntegrityError

    run_id = await _run_id(db_session)
    db_session.add(RunEvent(run_id=run_id, seq=1, type="step", payload={}))
    db_session.add(RunEvent(run_id=run_id, seq=1, type="step", payload={}))
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
