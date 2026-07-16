"""Outbound webhooks API and service tests."""

import json
import uuid

import httpx
import pytest

from app.main import app
from app.outbound_webhooks.service import OutboundWebhookService


@pytest.fixture
def hmac_service():
    return OutboundWebhookService()


def test_compute_and_verify_hmac(hmac_service):
    secret = "my-secret-key"
    payload = '{"event": "test"}'
    sig = hmac_service.compute_hmac_signature(secret, payload)
    assert isinstance(sig, str)
    assert len(sig) == 64  # SHA-256 hex digest
    assert hmac_service.verify_hmac_signature(secret, payload, sig)


def test_verify_hmac_rejects_wrong_signature(hmac_service):
    secret = "my-secret-key"
    payload = '{"event": "test"}'
    assert not hmac_service.verify_hmac_signature(secret, payload, "wrong-signature")


def test_verify_hmac_rejects_wrong_secret(hmac_service):
    sig = hmac_service.compute_hmac_signature("secret-a", "payload")
    assert not hmac_service.verify_hmac_signature("secret-b", "payload", sig)


def test_hmac_with_bytes_payload(hmac_service):
    secret = "secret"
    payload = b"bytes payload"
    sig = hmac_service.compute_hmac_signature(secret, payload)
    assert hmac_service.verify_hmac_signature(secret, payload, sig)


@pytest.mark.asyncio
async def test_outbound_webhook_crud(db_session, app_client, seed_project, monkeypatch):
    async def allow_public_test_url(url): pass
    monkeypatch.setattr("app.outbound_webhooks.router.validate_webhook_url", allow_public_test_url)
    pid = str(seed_project.id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as c:
        # Create
        r = await c.post("/api/v1/outbound-webhooks/", json={
            "project_id": pid,
            "name": "Test Webhook",
            "url": "https://example.com/webhook",
            "secret": "my-secret",
            "events": ["push", "pull_request"],
            "headers": {"X-Custom": "value"},
            "enabled": True,
        })
        assert r.status_code == 201, r.text
        data = r.json()
        assert data["name"] == "Test Webhook"
        assert data["url"] == "https://example.com/webhook"
        assert "secret" not in data
        assert data["secret_configured"] is True
        assert data["events"] == ["push", "pull_request"]
        assert data["headers"] == {"X-Custom": "value"}
        wh_id = data["id"]

        # List
        r = await c.get("/api/v1/outbound-webhooks/", params={"project_id": pid})
        assert r.status_code == 200
        items = r.json()
        assert any(i["id"] == wh_id for i in items)

        # Update
        r = await c.put(f"/api/v1/outbound-webhooks/{wh_id}", json={
            "name": "Updated Webhook",
            "enabled": False,
        })
        assert r.status_code == 200
        assert r.json()["name"] == "Updated Webhook"
        assert r.json()["enabled"] is False

        # Logs (should be empty)
        r = await c.get(f"/api/v1/outbound-webhooks/{wh_id}/logs")
        assert r.status_code == 200
        assert r.json() == []

        # Delete
        r = await c.delete(f"/api/v1/outbound-webhooks/{wh_id}")
        assert r.status_code == 204

        # Confirm deleted
        r = await c.get(f"/api/v1/outbound-webhooks/", params={"project_id": pid})
        assert r.status_code == 200
        assert not any(i["id"] == wh_id for i in r.json())


@pytest.mark.asyncio
async def test_deliver_webhook_records_log(db_session, seed_project, monkeypatch):
    async def allow_public_test_url(url): pass
    monkeypatch.setattr("app.outbound_webhooks.service.validate_webhook_url", allow_public_test_url)
    from app.models.outbound_webhook import OutboundWebhook

    webhook = OutboundWebhook(
        project_id=seed_project.id,
        name="Delivery Test",
        url="https://httpbin.org/post",
        secret="test-secret",
        enabled=True,
    )
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    # Note: This test uses real HTTP which may fail in isolated environments.
    # The delivery logic itself is tested through the service.
    log = await OutboundWebhookService.deliver_webhook(
        db_session,
        webhook,
        "push",
        {"test": "data"},
    )
    assert log.webhook_id == webhook.id
    assert log.event_type == "push"
    assert log.attempts >= 1


@pytest.mark.asyncio
async def test_deliver_to_project_webhooks_filters_by_event(
    db_session, seed_project
):
    from app.models.outbound_webhook import OutboundWebhook

    # Create webhook subscribed only to "push"
    webhook = OutboundWebhook(
        project_id=seed_project.id,
        name="Filtered Test",
        url="https://httpbin.org/post",
        events=json.dumps(["push"]),
        enabled=True,
    )
    db_session.add(webhook)
    await db_session.flush()

    # Deliver a "pull_request" event - should be filtered out
    logs = await OutboundWebhookService.deliver_to_project_webhooks(
        db_session, seed_project.id, "pull_request", {"test": "data"}
    )
    # The webhook subscribes to push only, so no delivery
    assert len(logs) == 0

@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://127.0.0.1/hook",
    "http://localhost/hook",
    "http://169.254.169.254/latest/meta-data",
    "file:///etc/passwd",
    "https://user:pass@example.com/hook",
])
async def test_webhook_url_rejects_unsafe_targets(url):
    from app.outbound_webhooks.security import validate_webhook_url

    with pytest.raises(ValueError):
        await validate_webhook_url(url)


@pytest.mark.asyncio
async def test_webhook_response_does_not_expose_secret(db_session, app_client, seed_project, monkeypatch):
    async def allow_public_test_url(url): pass
    monkeypatch.setattr("app.outbound_webhooks.router.validate_webhook_url", allow_public_test_url)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as c:
        r = await c.post("/api/v1/outbound-webhooks/", json={
            "project_id": str(seed_project.id),
            "name": "Secret Webhook",
            "url": "https://example.com/webhook",
            "secret": "never-return-this",
        })
    assert r.status_code == 201, r.text
    assert "secret" not in r.json()
    assert r.json()["secret_configured"] is True

@pytest.mark.asyncio
async def test_non_member_cannot_list_project_webhooks(db_session, app_client, seed_project):
    from app.core.deps import get_current_user
    from app.models.user import User

    outsider = User(username=f"outsider-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex[:8]}@test.invalid")
    db_session.add(outsider)
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get(
            "/api/v1/outbound-webhooks/", params={"project_id": str(seed_project.id)}
        )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_webhook_list_requires_project_scope(db_session, app_client):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://testserver"
    ) as c:
        r = await c.get("/api/v1/outbound-webhooks/")
    assert r.status_code == 400
