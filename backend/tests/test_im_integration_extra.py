"""Extra coverage for app.im_integration router and service.

All webhook HTTP calls are stubbed by monkeypatching httpx.AsyncClient;
no real network traffic happens.
"""

import json
import uuid

import httpx
import pytest
import pytest_asyncio

import app.im_integration.service as im_service_module
from app.im_integration.service import IMIntegrationService
from app.im_integration.schemas import IMNotification
from app.models.integration import Integration

IM_API = "/api/v1/im-integration"


# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status_code: int = 200):
        self.status_code = status_code


def _patch_httpx_post(monkeypatch, status_code: int = 200):
    """Replace httpx.AsyncClient with a fake that records POSTs."""
    posts = []

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None):
            posts.append({"url": url, "json": json})
            return FakeResponse(status_code)

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    return posts


async def _no_validate(url):
    return None


def _notification(**overrides) -> IMNotification:
    data = {"title": "Build failed", "message": "main branch is red"}
    data.update(overrides)
    return IMNotification(**data)


async def _make_integration(db_session, project_id, integration_type="feishu",
                            config=None, enabled=True):
    integration = Integration(
        project_id=project_id,
        integration_type=integration_type,
        name="IM test",
        config=config,
        webhook_token=uuid.uuid4().hex + uuid.uuid4().hex,
        enabled=enabled,
    )
    db_session.add(integration)
    await db_session.flush()
    await db_session.refresh(integration)
    return integration


@pytest_asyncio.fixture
async def client(app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# ---------------------------------------------------------------------------
# Router: POST /{integration_id}/send
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_notification_integration_not_found(client):
    res = await client.post(
        f"{IM_API}/{uuid.uuid4()}/send",
        json={"title": "t", "message": "m"},
    )
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_send_notification_success(client, db_session, seed_project, monkeypatch):
    integration = await _make_integration(
        db_session, seed_project.id,
        config=json.dumps({"webhook_url": "https://hook.example.com/x"}),
    )
    captured = {}

    async def fake_send(integration_type, config, notification):
        captured["args"] = (integration_type, config, notification)
        return True

    monkeypatch.setattr(IMIntegrationService, "send_im_notification", fake_send)

    res = await client.post(
        f"{IM_API}/{integration.id}/send",
        json={"title": "T", "message": "M"},
    )
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "message": "通知发送成功"}
    integration_type, config, notification = captured["args"]
    assert integration_type == "feishu"
    assert config == {"webhook_url": "https://hook.example.com/x"}
    assert notification.title == "T"


@pytest.mark.asyncio
async def test_send_notification_service_failure(client, db_session, seed_project, monkeypatch):
    integration = await _make_integration(db_session, seed_project.id)

    async def fake_send(integration_type, config, notification):
        return False

    monkeypatch.setattr(IMIntegrationService, "send_im_notification", fake_send)

    res = await client.post(
        f"{IM_API}/{integration.id}/send",
        json={"title": "T", "message": "M"},
    )
    assert res.status_code == 200
    assert res.json() == {"status": "error", "message": "通知发送失败"}


@pytest.mark.asyncio
async def test_send_notification_invalid_json_config_falls_back_to_empty(
    client, db_session, seed_project, monkeypatch
):
    integration = await _make_integration(db_session, seed_project.id, config="{oops")
    captured = {}

    async def fake_send(integration_type, config, notification):
        captured["config"] = config
        return True

    monkeypatch.setattr(IMIntegrationService, "send_im_notification", fake_send)

    res = await client.post(
        f"{IM_API}/{integration.id}/send", json={"title": "T", "message": "M"}
    )
    assert res.status_code == 200
    assert captured["config"] == {}


@pytest.mark.asyncio
async def test_send_notification_null_config_falls_back_to_empty(
    client, db_session, seed_project, monkeypatch
):
    integration = await _make_integration(db_session, seed_project.id, config=None)
    captured = {}

    async def fake_send(integration_type, config, notification):
        captured["config"] = config
        return True

    monkeypatch.setattr(IMIntegrationService, "send_im_notification", fake_send)

    res = await client.post(
        f"{IM_API}/{integration.id}/send", json={"title": "T", "message": "M"}
    )
    assert res.status_code == 200
    assert captured["config"] == {}


# ---------------------------------------------------------------------------
# Service.send_im_notification dispatch
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_im_notification_no_webhook_url():
    ok = await IMIntegrationService.send_im_notification(
        "feishu", {}, _notification()
    )
    assert ok is False


@pytest.mark.asyncio
async def test_send_im_notification_url_validation_failure(monkeypatch):
    async def bad_validate(url):
        raise ValueError("blocked")

    monkeypatch.setattr(im_service_module, "validate_outbound_url", bad_validate)
    ok = await IMIntegrationService.send_im_notification(
        "feishu", {"webhook_url": "https://hook.example.com/x"}, _notification()
    )
    assert ok is False


@pytest.mark.asyncio
async def test_send_im_notification_unsupported_type(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    ok = await IMIntegrationService.send_im_notification(
        "carrier-pigeon", {"webhook_url": "https://hook.example.com/x"}, _notification()
    )
    assert ok is False


# ---------------------------------------------------------------------------
# Service: Feishu
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_feishu_minimal_success(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    posts = _patch_httpx_post(monkeypatch, status_code=200)

    ok = await IMIntegrationService.send_im_notification(
        "feishu", {"webhook_url": "https://hook.example.com/feishu"}, _notification()
    )

    assert ok is True
    payload = posts[0]["json"]
    assert payload["msg_type"] == "interactive"
    assert payload["card"]["header"]["title"]["content"] == "Build failed"
    elements = payload["card"]["elements"]
    assert len(elements) == 1
    assert elements[0]["content"] == "main branch is red"


@pytest.mark.asyncio
async def test_send_feishu_with_url_and_mentions(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    posts = _patch_httpx_post(monkeypatch)

    ok = await IMIntegrationService.send_im_notification(
        "feishu",
        {"webhook_url": "https://hook.example.com/feishu"},
        _notification(url="https://app.example.com/x", mentions=["u1", "u2"]),
    )

    assert ok is True
    elements = posts[0]["json"]["card"]["elements"]
    assert len(elements) == 3
    action = elements[1]["actions"][0]
    assert action["url"] == "https://app.example.com/x"
    assert "<at user_id=u1>u1</at>" in elements[2]["content"]


@pytest.mark.asyncio
async def test_send_feishu_non_200_returns_false(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    _patch_httpx_post(monkeypatch, status_code=500)

    ok = await IMIntegrationService.send_im_notification(
        "feishu", {"webhook_url": "https://hook.example.com/feishu"}, _notification()
    )
    assert ok is False


# ---------------------------------------------------------------------------
# Service: DingTalk
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_dingtalk_with_url_no_secret(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    posts = _patch_httpx_post(monkeypatch)

    ok = await IMIntegrationService.send_im_notification(
        "dingtalk",
        {"webhook_url": "https://hook.example.com/ding"},
        _notification(url="https://app.example.com/build/9"),
    )

    assert ok is True
    post = posts[0]
    assert post["url"] == "https://hook.example.com/ding"
    text = post["json"]["markdown"]["text"]
    assert "[查看详情](https://app.example.com/build/9)" in text


@pytest.mark.asyncio
async def test_send_dingtalk_with_secret_signs_url(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    posts = _patch_httpx_post(monkeypatch)

    ok = await IMIntegrationService.send_im_notification(
        "dingtalk",
        {"webhook_url": "https://hook.example.com/ding?token=x", "secret": "s3cr3t"},
        _notification(),
    )

    assert ok is True
    url = posts[0]["url"]
    assert url.startswith("https://hook.example.com/ding?token=x&timestamp=")
    assert "&sign=" in url


@pytest.mark.asyncio
async def test_send_dingtalk_non_200_returns_false(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    _patch_httpx_post(monkeypatch, status_code=403)

    ok = await IMIntegrationService.send_im_notification(
        "dingtalk", {"webhook_url": "https://hook.example.com/ding"}, _notification()
    )
    assert ok is False


# ---------------------------------------------------------------------------
# Service: Slack
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_slack_minimal(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    posts = _patch_httpx_post(monkeypatch)

    ok = await IMIntegrationService.send_im_notification(
        "slack", {"webhook_url": "https://hook.example.com/slack"}, _notification()
    )

    assert ok is True
    blocks = posts[0]["json"]["blocks"]
    assert len(blocks) == 2
    assert blocks[0]["type"] == "header"
    assert blocks[1]["text"]["text"] == "main branch is red"


@pytest.mark.asyncio
async def test_send_slack_with_url_and_mentions(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    posts = _patch_httpx_post(monkeypatch)

    ok = await IMIntegrationService.send_im_notification(
        "slack",
        {"webhook_url": "https://hook.example.com/slack"},
        _notification(url="https://app.example.com/x", mentions=["U123"]),
    )

    assert ok is True
    blocks = posts[0]["json"]["blocks"]
    assert len(blocks) == 4
    assert blocks[2]["type"] == "actions"
    assert blocks[2]["elements"][0]["url"] == "https://app.example.com/x"
    assert "<@U123>" in blocks[3]["text"]["text"]


@pytest.mark.asyncio
async def test_send_slack_non_200_returns_false(monkeypatch):
    monkeypatch.setattr(im_service_module, "validate_outbound_url", _no_validate)
    _patch_httpx_post(monkeypatch, status_code=404)

    ok = await IMIntegrationService.send_im_notification(
        "slack", {"webhook_url": "https://hook.example.com/slack"}, _notification()
    )
    assert ok is False


# ---------------------------------------------------------------------------
# Service._extract_message_text edge cases
# ---------------------------------------------------------------------------


def test_extract_message_text_feishu_invalid_json_returns_raw():
    payload = {
        "event": {"message": {"message_type": "text", "content": "not-json{{"}}
    }
    assert IMIntegrationService._extract_message_text(payload, "feishu") == "not-json{{"


def test_extract_message_text_feishu_non_text_type_returns_content():
    payload = {
        "event": {"message": {"message_type": "image", "content": "img-content"}}
    }
    assert IMIntegrationService._extract_message_text(payload, "feishu") == "img-content"


def test_extract_message_text_dingtalk_non_text_returns_content_field():
    payload = {"msgtype": "image", "content": "some-content"}
    assert IMIntegrationService._extract_message_text(payload, "dingtalk") == "some-content"


def test_extract_message_text_slack_nested_elements():
    payload = {
        "event": {
            "blocks": [
                {
                    "elements": [
                        {
                            "type": "rich_text_section",
                            "elements": [{"text": {"text": "nested"}}],
                        },
                        {"text": {"text": "plain"}},
                    ]
                }
            ]
        }
    }
    result = IMIntegrationService._extract_message_text(payload, "slack")
    assert result == "nested plain"
