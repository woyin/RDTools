"""Concurrent independent transactions preserve one exact AI usage attribution."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from app.ai.usage import record_ai_usage
from app.models.ai_usage import AIUsageRecord
from app.models.project import Project
from app.models.user import User


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_concurrent_same_call_id_is_idempotent_and_rejects_other_attribution(
    pg_session,
    pg_session_factory,
):
    user = User(
        username=f"usage-{uuid.uuid4().hex[:8]}",
        email=f"usage-{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(user)
    await pg_session.flush()
    projects = [
        Project(
            name=f"Usage project {index}",
            key=f"U{uuid.uuid4().hex[:7].upper()}",
            owner_id=user.id,
        )
        for index in range(2)
    ]
    pg_session.add_all(projects)
    await pg_session.commit()
    call_id = f"usage-{uuid.uuid4().hex}"

    async def write(project_id):
        async with pg_session_factory() as db:
            result = await record_ai_usage(
                db,
                call_id=call_id,
                project_id=project_id,
                user_id=user.id,
                task_type="agent",
                provider="openai",
                model="gpt-4o-mini",
                prompt_tokens=10,
                completion_tokens=5,
                cached_tokens=0,
            )
            await db.commit()
            return result

    results = await asyncio.gather(write(projects[0].id), write(projects[0].id))
    assert sorted(duplicate for duplicate, _ in results) == [False, True]

    outcomes = await asyncio.gather(
        write(projects[0].id),
        write(projects[1].id),
        return_exceptions=True,
    )
    assert sum(isinstance(outcome, ValueError) for outcome in outcomes) == 1
    async with pg_session_factory() as reader:
        assert (
            await reader.scalar(
                select(func.count())
                .select_from(AIUsageRecord)
                .where(
                    AIUsageRecord.call_id == call_id,
                )
            )
            == 1
        )
        record = await reader.scalar(select(AIUsageRecord).where(AIUsageRecord.call_id == call_id))
        assert record is not None
        assert record.project_id == projects[0].id
