"""PostgreSQL concurrency checks for the inbound delivery inbox."""

from __future__ import annotations

import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import get_db
from app.execution.worker import run_worker_poll_once
from app.main import app
from app.models.delivery_webhook_event import DeliveryWebhookEvent
from app.models.integration import Integration, IntegrationEvent, IntegrationType
from app.models.project import Project
from app.models.user import User


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_concurrent_redelivery_and_workers_apply_one_effect(pg_session, pg_engine):
    owner = User(
        username=f"webhook-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex}@example.test",
    )
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(
        name="Webhook inbox",
        key=f"W{uuid.uuid4().hex[:7].upper()}",
        owner_id=owner.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    integration = Integration(
        project_id=project.id,
        integration_type=IntegrationType.generic_webhook.value,
        name="Concurrent receiver",
        config="{}",
        webhook_token=uuid.uuid4().hex,
        enabled=True,
    )
    pg_session.add(integration)
    await pg_session.commit()

    sessions = async_sessionmaker(pg_engine, expire_on_commit=False)

    async def override_db():
        async with sessions() as db:
            try:
                yield db
                await db.commit()
            except BaseException:
                await db.rollback()
                raise

    app.dependency_overrides[get_db] = override_db
    payload = {"event_id": "provider-event-1", "event_type": "completed"}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            responses = await asyncio.gather(*[
                client.post(
                    f"/api/v1/integrations/webhooks/{integration.id}/{integration.webhook_token}",
                    headers={"x-delivery-id": "concurrent-delivery-1"},
                    json=payload,
                )
                for _ in range(2)
            ])
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert [response.status_code for response in responses] == [200, 200]
    assert sorted(response.json()["duplicated"] for response in responses) == [False, True]
    assert sum(await asyncio.gather(
        run_worker_poll_once(sessions, "webhook-worker-a"),
        run_worker_poll_once(sessions, "webhook-worker-b"),
    )) == 1

    async with sessions() as reader:
        assert await reader.scalar(select(func.count()).select_from(DeliveryWebhookEvent)) == 1
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.status == "processed"
        assert await reader.scalar(select(func.count()).select_from(IntegrationEvent)) == 1
