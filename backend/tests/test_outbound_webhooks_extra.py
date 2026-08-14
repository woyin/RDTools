"""Extra coverage tests for app.outbound_webhooks router, service, schemas.

Targets uncovered branches:
- router: invalid-URL 400s on create/update, 404s on update/delete/logs,
  events/headers JSON serialization on update, and the /test endpoint.
- service: header parsing, retry/exception paths, event subscription filter.
- schemas: string-encoded events/headers coercion.

All HTTP delivery is faked; no network access happens.
"""

import json
import uuid

import httpx
import pytest

from app.models.outbound_webhook import OutboundWebhook
from app.outbound_webhooks import schemas as ow_schemas
from app.outbound_webhooks.service import OutboundWebhookService


def _make_client(app_client):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    )


async def _allow_url(_url):
    return None


async def _deny_url(_url):
    raise ValueError("blocked url")


class _FakeResponse:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


def _install_fake_client(monkeypatch, responder):
    """Patch httpx.AsyncClient globally with a fake.

    ``responder(url, headers)`` returns a _FakeResponse or raises.
    Captured calls are returned via the list passed to the caller.
    Note: any real ASGI test client must be constructed BEFORE calling this.
    """
    calls: list[dict] = []

    class _FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, content=None, json=None, headers=None):
            calls.append(
                {"url": url, "content": content, "json": json, "headers": headers}
            )
            return responder(url, headers)

    monkeypatch.setattr("httpx.AsyncClient", _FakeAsyncClient)
    return calls


# ---------------------------------------------------------------------------
# Router: create/update/delete/logs edge branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_webhook_invalid_url_returns_400(
    db_session, app_client, seed_project, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.router.validate_webhook_url", _deny_url
    )
    async with _make_client(app_client) as c:
        r = await c.post(
            "/api/v1/outbound-webhooks/",
            json={
                "project_id": str(seed_project.id),
                "name": "bad",
                "url": "http://evil.internal/hook",
            },
        )
    assert r.status_code == 400
    assert r.json()["detail"] == "blocked url"


@pytest.mark.asyncio
async def test_update_webhook_not_found(db_session, app_client):
    async with _make_client(app_client) as c:
        r = await c.put(
            f"/api/v1/outbound-webhooks/{uuid.uuid4()}", json={"name": "x"}
        )
    assert r.status_code == 404
    assert r.json()["detail"] == "Webhook 不存在"


@pytest.mark.asyncio
async def test_update_webhook_invalid_url_returns_400(
    db_session, app_client, seed_project, monkeypatch
):
    webhook = OutboundWebhook(
        project_id=seed_project.id,
        name="wh",
        url="https://example.com/hook",
        enabled=True,
    )
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    monkeypatch.setattr(
        "app.outbound_webhooks.router.validate_webhook_url", _deny_url
    )
    async with _make_client(app_client) as c:
        r = await c.put(
            f"/api/v1/outbound-webhooks/{webhook.id}",
            json={"url": "http://evil.internal/hook"},
        )
    assert r.status_code == 400
    assert r.json()["detail"] == "blocked url"


@pytest.mark.asyncio
async def test_update_webhook_serializes_events_and_headers(
    db_session, app_client, seed_project, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.router.validate_webhook_url", _allow_url
    )
    webhook = OutboundWebhook(
        project_id=seed_project.id,
        name="wh",
        url="https://example.com/hook",
        enabled=True,
    )
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    async with _make_client(app_client) as c:
        r = await c.put(
            f"/api/v1/outbound-webhooks/{webhook.id}",
            json={
                "url": "https://example.com/hook2",
                "events": ["push", "tag"],
                "headers": {"X-Api": "1"},
            },
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["events"] == ["push", "tag"]
    assert body["headers"] == {"X-Api": "1"}
    # Raw DB columns are JSON strings.
    assert json.loads(webhook.events) == ["push", "tag"]
    assert json.loads(webhook.headers) == {"X-Api": "1"}


@pytest.mark.asyncio
async def test_delete_webhook_not_found(db_session, app_client):
    async with _make_client(app_client) as c:
        r = await c.delete(f"/api/v1/outbound-webhooks/{uuid.uuid4()}")
    assert r.status_code == 404
    assert r.json()["detail"] == "Webhook 不存在"


@pytest.mark.asyncio
async def test_webhook_logs_not_found(db_session, app_client):
    async with _make_client(app_client) as c:
        r = await c.get(f"/api/v1/outbound-webhooks/{uuid.uuid4()}/logs")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Router: /test endpoint
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_test_endpoint_invalid_url_returns_400(app_client, monkeypatch):
    monkeypatch.setattr(
        "app.outbound_webhooks.router.validate_webhook_url", _deny_url
    )
    async with _make_client(app_client) as c:
        r = await c.post(
            "/api/v1/outbound-webhooks/test",
            json={"url": "http://evil.internal/x", "payload": {"a": 1}},
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_test_endpoint_success_with_secret_and_headers(
    app_client, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.router.validate_webhook_url", _allow_url
    )
    # Build the ASGI transport client BEFORE swapping httpx.AsyncClient.
    async with _make_client(app_client) as c:
        calls = _install_fake_client(monkeypatch, lambda url, headers: _FakeResponse(200, "pong"),
        )
        r = await c.post(
            "/api/v1/outbound-webhooks/test",
            json={
                "url": "https://example.com/hook",
                "secret": "s3cret",
                "headers": {"X-Custom": "v"},
                "payload": {"event": "ping"},
            },
        )
    assert r.status_code == 200
    body = r.json()
    assert body == {"success": True, "status_code": 200, "response_body": "pong"}
    sent = calls[0]
    assert sent["headers"]["Content-Type"] == "application/json"
    assert sent["headers"]["X-Custom"] == "v"
    assert "X-Webhook-Signature" in sent["headers"]
    expected_sig = OutboundWebhookService.compute_hmac_signature(
        "s3cret", sent["content"]
    )
    assert sent["headers"]["X-Webhook-Signature"] == expected_sig


@pytest.mark.asyncio
async def test_test_endpoint_non_2xx_reports_failure(app_client, monkeypatch):
    monkeypatch.setattr(
        "app.outbound_webhooks.router.validate_webhook_url", _allow_url
    )
    async with _make_client(app_client) as c:
        _install_fake_client(monkeypatch, lambda url, headers: _FakeResponse(500, "boom"),
        )
        r = await c.post(
            "/api/v1/outbound-webhooks/test",
            json={"url": "https://example.com/hook", "payload": {"a": 1}},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is False
    assert body["status_code"] == 500
    assert body["response_body"] == "boom"


@pytest.mark.asyncio
async def test_test_endpoint_connection_error(app_client, monkeypatch):
    monkeypatch.setattr(
        "app.outbound_webhooks.router.validate_webhook_url", _allow_url
    )

    def _raise(url, headers):
        raise httpx.ConnectError("connection refused")

    async with _make_client(app_client) as c:
        _install_fake_client(monkeypatch, _raise)
        r = await c.post(
            "/api/v1/outbound-webhooks/test",
            json={"url": "https://example.com/hook", "payload": {"a": 1}},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is False
    assert body["status_code"] is None
    assert "connection refused" in body["response_body"]


# ---------------------------------------------------------------------------
# Service: delivery branches (all HTTP faked)
# ---------------------------------------------------------------------------


def _make_webhook(project_id, **overrides) -> OutboundWebhook:
    defaults = dict(
        project_id=project_id,
        name="svc-wh",
        url="https://example.com/hook",
        enabled=True,
    )
    defaults.update(overrides)
    return OutboundWebhook(**defaults)


@pytest.mark.asyncio
async def test_deliver_webhook_success_first_attempt(
    db_session, seed_project, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.service.validate_webhook_url", _allow_url
    )
    calls = _install_fake_client(monkeypatch, lambda url, headers: _FakeResponse(204, ""),
    )
    webhook = _make_webhook(
        seed_project.id,
        secret="top-secret",
        headers=json.dumps({"X-Extra": "yes"}),
    )
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    log = await OutboundWebhookService.deliver_webhook(
        db_session, webhook, "push", {"k": "v"}
    )
    assert log.success is True
    assert log.attempts == 1
    assert log.status_code == 204
    assert log.delivered_at is not None
    sent = calls[0]
    assert sent["headers"]["X-Extra"] == "yes"
    assert sent["headers"]["X-Webhook-Signature"] == (
        OutboundWebhookService.compute_hmac_signature("top-secret", sent["content"])
    )


@pytest.mark.asyncio
async def test_deliver_webhook_retries_on_server_error(
    db_session, seed_project, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.service.validate_webhook_url", _allow_url
    )
    calls = _install_fake_client(monkeypatch, lambda url, headers: _FakeResponse(500, "server error"),
    )
    webhook = _make_webhook(seed_project.id)
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    log = await OutboundWebhookService.deliver_webhook(
        db_session, webhook, "push", {"k": "v"}
    )
    assert log.success is False
    assert log.attempts == 3
    assert log.status_code == 500
    assert log.delivered_at is None
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_deliver_webhook_retries_on_transport_exception(
    db_session, seed_project, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.service.validate_webhook_url", _allow_url
    )

    def _raise(url, headers):
        raise httpx.ConnectError("dns failure")

    calls = _install_fake_client(monkeypatch, _raise
    )
    webhook = _make_webhook(seed_project.id)
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    log = await OutboundWebhookService.deliver_webhook(
        db_session, webhook, "push", {"k": "v"}
    )
    assert log.success is False
    assert log.attempts == 3
    assert log.status_code is None
    assert "dns failure" in log.response_body
    assert log.delivered_at is None


@pytest.mark.asyncio
async def test_deliver_webhook_invalid_headers_json_is_ignored(
    db_session, seed_project, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.service.validate_webhook_url", _allow_url
    )
    calls = _install_fake_client(monkeypatch, lambda url, headers: _FakeResponse(200, "ok"),
    )
    webhook = _make_webhook(seed_project.id, headers="{not-valid-json")
    db_session.add(webhook)
    await db_session.flush()
    await db_session.refresh(webhook)

    log = await OutboundWebhookService.deliver_webhook(
        db_session, webhook, "push", {"k": "v"}
    )
    assert log.success is True
    assert calls[0]["headers"] == {"Content-Type": "application/json"}


@pytest.mark.asyncio
async def test_deliver_to_project_webhooks_event_filter_and_bad_json(
    db_session, seed_project, monkeypatch
):
    monkeypatch.setattr(
        "app.outbound_webhooks.service.validate_webhook_url", _allow_url
    )
    _install_fake_client(monkeypatch, lambda url, headers: _FakeResponse(200, "ok"),
    )

    # Invalid events JSON -> treated as subscribed (delivery proceeds).
    bad_json = _make_webhook(seed_project.id, name="bad-json", events="{oops")
    # Non-list events JSON -> treated as subscribed.
    non_list = _make_webhook(seed_project.id, name="non-list", events='{"a": 1}')
    # Matching subscription -> delivered.
    matching = _make_webhook(
        seed_project.id, name="matching", events=json.dumps(["push"])
    )
    # Non-matching subscription -> skipped.
    non_matching = _make_webhook(
        seed_project.id, name="non-matching", events=json.dumps(["tag"])
    )
    # Disabled -> excluded by the query.
    disabled = _make_webhook(seed_project.id, name="disabled", enabled=False)
    for wh in (bad_json, non_list, matching, non_matching, disabled):
        db_session.add(wh)
    await db_session.flush()

    logs = await OutboundWebhookService.deliver_to_project_webhooks(
        db_session, seed_project.id, "push", {"k": "v"}
    )
    delivered_names = {log.webhook_id for log in logs}
    assert delivered_names == {bad_json.id, non_list.id, matching.id}
    assert len(logs) == 3
    assert all(log.success for log in logs)


# ---------------------------------------------------------------------------
# Schemas: string-encoded events/headers coercion
# ---------------------------------------------------------------------------


def test_create_schema_coerces_string_events_and_headers():
    data = ow_schemas.OutboundWebhookCreate(
        project_id=uuid.uuid4(),
        name="wh",
        url="https://example.com/hook",
        events='["push", "tag"]',
        headers='{"X-A": "1"}',
    )
    assert data.events == ["push", "tag"]
    assert data.headers == {"X-A": "1"}


def test_update_schema_coerces_string_events_and_headers():
    data = ow_schemas.OutboundWebhookUpdate(
        events='["release"]',
        headers='{"X-B": "2"}',
    )
    assert data.events == ["release"]
    assert data.headers == {"X-B": "2"}


def test_update_schema_accepts_native_types():
    data = ow_schemas.OutboundWebhookUpdate(events=["a"], headers={"k": "v"})
    assert data.events == ["a"]
    assert data.headers == {"k": "v"}
