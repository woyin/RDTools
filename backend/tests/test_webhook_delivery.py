"""Tests for P12: Git/CI Webhook verification and deduplication."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.execution.worker import run_worker_poll_once
from app.models.delivery_webhook_event import DeliveryWebhookEvent
from app.models.integration import Integration, IntegrationEvent, IntegrationType


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_webhook_deduplication_by_delivery_id(db_session, app_client, seed_project):
    """P12: Duplicate webhook delivery with same X-GitHub-Delivery returns 200 replayed."""
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.github.value,
        name="GitHub Integration",
        config="{}",
        webhook_token="secret-token-123",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()

    headers = {
        "x-github-delivery": "delivery-uuid-999",
        "x-github-event": "push",
    }
    payload = {
        "ref": "refs/heads/main",
        "commits": [],
    }

    async with await _client(app_client) as c:
        # First delivery: processed
        r1 = await c.post(
            f"/api/v1/integrations/webhooks/{integration.id}/secret-token-123",
            headers=headers,
            json=payload,
        )
        assert r1.status_code == 200
        assert r1.json().get("duplicated") is not True

        # Second delivery: deduplicated
        r2 = await c.post(
            f"/api/v1/integrations/webhooks/{integration.id}/secret-token-123",
            headers=headers,
            json=payload,
        )
        assert r2.status_code == 200
        data2 = r2.json()
        assert data2.get("duplicated") is True
        assert data2.get("replayed") is True

        changed = await c.post(
            f"/api/v1/integrations/webhooks/{integration.id}/secret-token-123",
            headers=headers,
            json={"ref": "refs/heads/release", "commits": []},
        )
        assert changed.status_code == 409


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
@pytest.mark.parametrize(
    ("repository", "valid_signature"),
    [("org/repo", False), ("attacker/other", True)],
)
async def test_webhook_rejects_bad_signature_or_unbound_repository_without_receipt(
    repository, valid_signature, db_session, app_client, seed_project,
):
    secret = "provider-signing-secret"
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.github.value,
        name="Signed repository webhook",
        config=json.dumps({
            "repo_url": "https://github.com/org/repo.git",
            "webhook_secret": secret,
        }),
        webhook_token="signed-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    body = json.dumps({
        "repository": {"full_name": repository},
        "ref": "refs/heads/main",
        "commits": [],
    }, separators=(",", ":")).encode()
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    signature = f"sha256={digest}" if valid_signature else f"sha256={'0' * 64}"

    async with await _client(app_client) as client:
        response = await client.post(
            f"/api/v1/integrations/webhooks/{integration.id}/signed-token",
            headers={
                "x-github-delivery": f"signed-{valid_signature}",
                "x-github-event": "push",
                "x-hub-signature-256": signature,
                "content-type": "application/json",
            },
            content=body,
        )

    assert response.status_code == 403
    assert await db_session.scalar(select(func.count()).select_from(DeliveryWebhookEvent)) == 0
    assert await db_session.scalar(select(func.count()).select_from(IntegrationEvent)) == 0


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_webhook_invalid_token_rejected(db_session, app_client, seed_project):
    """P12: Invalid token is strictly rejected with 403."""
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.github.value,
        name="GitHub Repo",
        config="{}",
        webhook_token="real-token-456",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/integrations/webhooks/{integration.id}/wrong-token",
            json={"action": "opened"},
        )
        assert r.status_code == 403


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_webhook_requires_stable_delivery_id_without_mutating_state(
    db_session, app_client, seed_project,
):
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.generic_webhook.value,
        name="ID-required webhook",
        config="{}",
        webhook_token="id-required-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    async with await _client(app_client) as client:
        response = await client.post(
            f"/api/v1/integrations/webhooks/{integration.id}/id-required-token",
            json={"event_type": "completed"},
        )
    assert response.status_code == 400
    assert await db_session.scalar(select(func.count()).select_from(DeliveryWebhookEvent)) == 0
    assert await db_session.scalar(select(func.count()).select_from(IntegrationEvent)) == 0


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_webhook_replay_remains_idempotent_for_legacy_receipt_rows(
    db_session, app_client, seed_project,
):
    payload = {"ref": "refs/heads/main", "commits": []}
    legacy_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8"),
    ).hexdigest()
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.github.value,
        name="Legacy receipt webhook",
        config="{}",
        webhook_token="legacy-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    db_session.add(DeliveryWebhookEvent(
        integration_id=integration.id,
        provider=integration.integration_type,
        delivery_id="legacy-delivery-1",
        event_type="push",
        payload_hash=legacy_hash,
        status="processed",
    ))
    await db_session.flush()

    async with await _client(app_client) as client:
        response = await client.post(
            f"/api/v1/integrations/webhooks/{integration.id}/legacy-token",
            headers={"x-github-delivery": "legacy-delivery-1"},
            json=payload,
        )
    assert response.status_code == 200
    assert response.json()["duplicated"] is True
    assert await db_session.scalar(select(func.count()).select_from(DeliveryWebhookEvent)) == 1


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_webhook_oversize_payload_is_rejected_without_receipt(
    db_session, app_client, seed_project,
):
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.generic_webhook.value,
        name="Size-limited webhook",
        config="{}",
        webhook_token="size-limit-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    async with await _client(app_client) as client:
        response = await client.post(
            f"/api/v1/integrations/webhooks/{integration.id}/size-limit-token",
            headers={"x-delivery-id": "oversize-delivery"},
            content=b"x" * (1_048_576 + 1),
        )
    assert response.status_code == 413
    assert await db_session.scalar(select(func.count()).select_from(DeliveryWebhookEvent)) == 0


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_webhook_is_durable_before_worker_processes_it(
    db_session, app_client, seed_project, monkeypatch,
):
    from app.core.config import get_settings

    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.generic_webhook.value,
        name="Durable webhook",
        config="{}",
        webhook_token="durable-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    payload = {
        "event_type": "build.completed", "status": "success",
        "authorization": "Bearer webhook-payload-canary",
    }

    async with await _client(app_client) as client:
        response = await client.post(
            f"/api/v1/integrations/webhooks/{integration.id}/durable-token",
            headers={"x-delivery-id": "delivery-durable-1"},
            json=payload,
        )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["processed"] is False
    await db_session.commit()
    stored = await db_session.scalar(select(DeliveryWebhookEvent))
    assert stored is not None and stored.status == "received"
    assert stored.payload is not None and "webhook-payload-canary" not in stored.payload
    assert "[REDACTED]" in stored.payload
    assert await db_session.scalar(select(func.count()).select_from(IntegrationEvent)) == 0

    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    monkeypatch.setattr(get_settings().execution, "webhook_processing_enabled", False)
    assert await run_worker_poll_once(sessions, "paused-webhook-worker") == 0
    async with sessions() as reader:
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.status == "received" and event.payload is not None
        assert await reader.scalar(select(func.count()).select_from(IntegrationEvent)) == 0

    monkeypatch.setattr(get_settings().execution, "webhook_processing_enabled", True)
    assert await run_worker_poll_once(sessions, "webhook-worker") == 1

    async with sessions() as reader:
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.status == "processed"
        assert event.payload_hash
        assert await reader.scalar(select(func.count()).select_from(IntegrationEvent)) == 1
        original_hash = event.payload_hash
        event.payload_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await reader.commit()

    assert await run_worker_poll_once(sessions, "retention-worker") == 0
    async with sessions() as reader:
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.payload is None
        assert event.payload_hash == original_hash
        assert event.status == "processed"


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_delivery_handler_failure_is_retryable_and_applies_effect_once(
    db_session, app_client, seed_project, monkeypatch,
):
    from app.integrations.service import IntegrationService

    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.generic_webhook.value,
        name="Retry webhook",
        config="{}",
        webhook_token="retry-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    payload = {"event_id": "retry-event", "event_type": "build.completed"}
    async with await _client(app_client) as client:
        response = await client.post(
            f"/api/v1/integrations/webhooks/{integration.id}/retry-token",
            headers={"x-delivery-id": "delivery-retry-1"},
            json=payload,
        )
    assert response.status_code == 200
    await db_session.commit()

    original_record_event = IntegrationService.record_event
    calls = 0

    async def fail_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary downstream failure")
        return await original_record_event(*args, **kwargs)

    monkeypatch.setattr(IntegrationService, "record_event", fail_once)
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    assert await run_worker_poll_once(sessions, "retry-worker") == 1
    async with sessions() as reader:
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.status == "retryable"
        assert event.attempt_count == 1
        assert event.error_detail == "RuntimeError"
        assert await reader.scalar(select(func.count()).select_from(IntegrationEvent)) == 0
        event.available_at = datetime.now(UTC) - timedelta(seconds=1)
        await reader.commit()

    assert await run_worker_poll_once(sessions, "retry-worker-2") == 1
    async with sessions() as reader:
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.status == "processed"
        assert event.attempt_count == 2
        assert await reader.scalar(select(func.count()).select_from(IntegrationEvent)) == 1


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_expired_processing_lease_recovers_after_worker_crash(
    db_session, seed_project,
):
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.generic_webhook.value,
        name="Crash recovery webhook",
        config="{}",
        webhook_token="crash-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    expired_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.add(DeliveryWebhookEvent(
        integration_id=integration.id,
        provider=integration.integration_type,
        delivery_id="delivery-crash-1",
        event_type="build.completed",
        payload_hash="a" * 64,
        payload=json.dumps({"event_id": "crash-event", "event_type": "build.completed"}),
        status="processing",
        attempt_count=1,
        available_at=expired_at,
        lease_owner="crashed-worker",
        lease_token=uuid.uuid4(),
        lease_expires_at=expired_at,
    ))
    await db_session.commit()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)

    assert await run_worker_poll_once(sessions, "recovery-worker") == 1

    async with sessions() as reader:
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.status == "processed"
        assert event.attempt_count == 2
        assert await reader.scalar(select(func.count()).select_from(IntegrationEvent)) == 1


@pytest.mark.asyncio
@pytest.mark.ai_native_webhook
async def test_delivery_after_final_attempt_moves_to_dead_letter(
    db_session, seed_project, monkeypatch,
):
    from app.integrations.service import IntegrationService

    async def fail_permanently(*_args, **_kwargs):
        raise RuntimeError("provider handler unavailable")

    monkeypatch.setattr(IntegrationService, "record_event", fail_permanently)
    integration = Integration(
        project_id=seed_project.id,
        integration_type=IntegrationType.generic_webhook.value,
        name="Dead-letter webhook",
        config="{}",
        webhook_token="dead-letter-token",
        enabled=True,
    )
    db_session.add(integration)
    await db_session.flush()
    expired_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.add(DeliveryWebhookEvent(
        integration_id=integration.id,
        provider=integration.integration_type,
        delivery_id="delivery-final-attempt",
        event_type="completed",
        payload_hash="b" * 64,
        payload=json.dumps({"event_id": "final-attempt"}),
        status="processing",
        attempt_count=4,
        available_at=expired_at,
        lease_owner="last-worker",
        lease_token=uuid.uuid4(),
        lease_expires_at=expired_at,
    ))
    await db_session.commit()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)

    assert await run_worker_poll_once(sessions, "final-worker") == 1

    async with sessions() as reader:
        event = await reader.scalar(select(DeliveryWebhookEvent))
        assert event is not None and event.status == "dead_letter"
        assert event.attempt_count == 5
        assert event.payload_expires_at is not None
        assert await reader.scalar(select(func.count()).select_from(IntegrationEvent)) == 0
