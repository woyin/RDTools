"""Independent PostgreSQL sessions protect publication intent and claim uniqueness."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.delivery.publication import (
    claim_publication_intent,
    create_publication_intent,
)
from app.delivery.publication_schemas import PublicationIntentCreate
from app.models.delivery_publication import DeliveryPublicationIntent
from app.models.project import Project
from app.models.user import User
from app.work_items.access import WorkItemPrincipal
from tests.fixtures.publication import create_approved_publication_source


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
async def test_concurrent_create_and_claim_return_one_postgres_intent(
    pg_session,
    pg_session_factory,
):
    user = User(
        username=f"publication-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(user)
    await pg_session.flush()
    project = Project(
        name="Concurrent publication intent",
        key=f"P{uuid.uuid4().hex[:7].upper()}",
        owner_id=user.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    source = await create_approved_publication_source(pg_session, user, project)
    await pg_session.commit()

    request = PublicationIntentCreate(
        operation_id=f"parallel-{uuid.uuid4().hex}",
        project_id=project.id,
        repository_id=uuid.UUID(source["repository_id"]),
        artifact_id=uuid.UUID(source["artifact_id"]),
        approval_id=uuid.UUID(source["approval_id"]),
        target_branch=source["target_branch"],
    )

    async def submit_intent() -> tuple[uuid.UUID, str]:
        async with pg_session_factory() as db:
            actor = await db.get(User, user.id)
            assert actor is not None
            intent = await create_publication_intent(
                db,
                WorkItemPrincipal(actor),
                request,
            )
            await db.commit()
            return intent.id, intent.external_marker

    results = await asyncio.gather(submit_intent(), submit_intent())
    assert results[0] == results[1]

    async with pg_session_factory() as reader:
        assert await reader.scalar(select(func.count()).select_from(DeliveryPublicationIntent)) == 1
        actor = await reader.get(User, user.id)
        assert actor is not None
        with pytest.raises(HTTPException) as conflict:
            await create_publication_intent(
                reader,
                WorkItemPrincipal(actor),
                request.model_copy(update={"target_branch": "develop"}),
            )
        assert conflict.value.status_code == 409

    intent_id = results[0][0]

    async def claim() -> uuid.UUID | None:
        async with pg_session_factory() as db:
            row = await claim_publication_intent(
                db,
                intent_id=intent_id,
                worker_id=f"worker-{uuid.uuid4().hex[:8]}",
            )
            await db.commit()
            return row.lease_token if row is not None else None

    lease_tokens = await asyncio.gather(claim(), claim())
    assert sum(token is not None for token in lease_tokens) == 1
    async with pg_session_factory() as reader:
        intent = await reader.get(DeliveryPublicationIntent, intent_id)
        assert intent is not None
        assert intent.attempt_count == 1
        assert intent.lease_token in lease_tokens
