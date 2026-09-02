"""AI decision ledger service: write, query, aggregate, transactional."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.decisions import decision_summary, list_decisions, record_decision
from app.models.ai_decision import AIDecisionEvent


@pytest.mark.asyncio
async def test_record_and_list_decisions(db_session: AsyncSession, seed_user):
    subject = uuid.uuid4()
    await record_decision(
        db_session,
        subject_type="schedule_suggestion",
        subject_id=subject,
        decision="accepted",
        user_id=seed_user.id,
    )
    await record_decision(
        db_session,
        subject_type="test_case_draft",
        subject_id=uuid.uuid4(),
        decision="rejected",
        user_id=seed_user.id,
    )

    events = await list_decisions(db_session)
    assert len(events) == 2

    only_schedule = await list_decisions(db_session, subject_type="schedule_suggestion")
    assert len(only_schedule) == 1
    assert only_schedule[0].decision == "accepted"
    assert str(only_schedule[0].subject_id) == str(subject)

    by_subject = await list_decisions(db_session, subject_id=subject)
    assert len(by_subject) == 1


@pytest.mark.asyncio
async def test_record_decision_rejects_unknown_value(db_session: AsyncSession):
    with pytest.raises(ValueError):
        await record_decision(
            db_session,
            subject_type="schedule_suggestion",
            subject_id=uuid.uuid4(),
            decision="maybe",
        )


@pytest.mark.asyncio
async def test_decision_summary_counts(db_session: AsyncSession):
    for decision in ("accepted", "accepted", "rejected", "modified"):
        await record_decision(
            db_session,
            subject_type="schedule_suggestion",
            subject_id=uuid.uuid4(),
            decision=decision,
        )
    summary = await decision_summary(db_session, subject_type="schedule_suggestion")
    assert summary == {"accepted": 2, "rejected": 1, "modified": 1}


@pytest.mark.asyncio
async def test_ledger_is_transactional_with_caller(db_session: AsyncSession):
    await record_decision(
        db_session,
        subject_type="schedule_suggestion",
        subject_id=uuid.uuid4(),
        decision="accepted",
    )
    await db_session.rollback()

    remaining = (await db_session.execute(select(AIDecisionEvent))).scalars().all()
    assert remaining == []
