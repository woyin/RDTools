"""JR-A02: AI availability status endpoint and explicit failure modes.

- GET /api/v1/ai/status reports provider availability without any secret.
- Unconfigured AI: every /ai/* endpoint answers 503 ai_not_configured without
  ever contacting an upstream provider.
- Empty upstream content: 502 ai_empty_response, and no AI Draft record.
"""

import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai.providers.base import AIProvider
from app.core.config import get_settings
from app.models.ai_draft import AIDraft


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _unconfigure(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings.ai, "stub_responses", False)
    monkeypatch.setattr(settings.ai.providers.openai, "api_key", "")
    monkeypatch.setattr(settings.ai.providers.anthropic, "api_key", "")
    monkeypatch.setattr(settings.ai.providers.google, "api_key", "")


class _EmptyProvider(AIProvider):
    """Provider double that always answers with empty content."""

    usage_observer = None  # opt into ContextualAIProvider wrapping

    def __init__(self) -> None:
        self.calls = 0

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        self.calls += 1
        return ""

    async def stream_completion(self, messages: list[dict[str, str]], **kwargs):
        if False:
            yield ""


@pytest.mark.asyncio
async def test_status_reports_unconfigured_without_any_secret(client, monkeypatch):
    secret = f"sk-secret-{uuid.uuid4().hex}"
    settings = get_settings()
    monkeypatch.setattr(settings.ai, "stub_responses", False)
    monkeypatch.setattr(settings.ai.providers.openai, "api_key", secret)
    monkeypatch.setattr(settings.ai.providers.openai, "model", "gpt-test")
    monkeypatch.setattr(settings.ai.embedding, "model", "text-embedding-3-small")

    res = await client.get("/api/v1/ai/status")
    assert res.status_code == 200
    body = res.json()
    assert body["configured"] is True
    assert body["provider"] == "openai"
    assert body["model"] == "gpt-test"
    assert "api_host" in body
    assert body["embedding"]["available"] is True
    assert body["embedding"]["mode"] == "semantic"
    assert body["embedding"]["model"] == "text-embedding-3-small"
    assert body["stub_responses"] is False
    # The serialized response must not contain the key value or a key field.
    assert secret not in json.dumps(body)
    assert "api_key" not in json.dumps(body)


@pytest.mark.asyncio
async def test_status_reports_unconfigured_and_keyword_embedding(client, monkeypatch):
    _unconfigure(monkeypatch)
    res = await client.get("/api/v1/ai/status")
    assert res.status_code == 200
    body = res.json()
    assert body["configured"] is False
    assert body["embedding"]["available"] is False
    assert body["embedding"]["mode"] == "keyword"


@pytest.mark.asyncio
async def test_status_reports_stub_mode_as_configured(client, monkeypatch):
    monkeypatch.setattr(get_settings().ai, "stub_responses", True)
    res = await client.get("/api/v1/ai/status")
    assert res.status_code == 200
    body = res.json()
    assert body["configured"] is True
    assert body["stub_responses"] is True


@pytest.mark.asyncio
async def test_unconfigured_ai_endpoint_returns_503_without_upstream_call(
    client, monkeypatch
):
    _unconfigure(monkeypatch)

    async def _forbidden():
        raise AssertionError("provider must not be constructed when unconfigured")

    monkeypatch.setattr("app.ai.service.get_provider", _forbidden)

    res = await client.post(
        "/api/v1/ai/estimate-effort", json={"work_item": {"title": "登录功能"}}
    )
    assert res.status_code == 503
    assert res.json()["code"] == "ai_not_configured"


@pytest.mark.asyncio
async def test_empty_upstream_response_returns_502(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings.ai, "stub_responses", False)
    monkeypatch.setattr(settings.ai.providers.openai, "api_key", "sk-test")
    provider = _EmptyProvider()
    monkeypatch.setattr("app.ai.service.get_provider", lambda: provider)

    res = await client.post(
        "/api/v1/ai/estimate-effort", json={"work_item": {"title": "登录功能"}}
    )
    assert res.status_code == 502
    assert res.json()["code"] == "ai_empty_response"
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_empty_upstream_response_creates_no_intake_draft(
    client, db_session, monkeypatch, seed_project
):
    settings = get_settings()
    monkeypatch.setattr(settings.ai, "stub_responses", False)
    monkeypatch.setattr(settings.ai.providers.openai, "api_key", "sk-test")
    monkeypatch.setattr("app.ai.service.get_provider", lambda: _EmptyProvider())

    async def no_budget_reservation(*_args, **_kwargs):
        return None

    # Budget reservations use the app's global session; this route-level test
    # uses an isolated request session, so leave the budget behavior to its
    # dedicated project-control tests and exercise the provider response here.
    monkeypatch.setattr("app.ai.budget.reserve_ai_budget", no_budget_reservation)

    res = await client.post(
        "/api/v1/work-items/intake/drafts",
        json={"project_id": str(seed_project.id), "raw_text": "做一个需求"},
    )
    assert res.status_code == 502
    assert res.json()["code"] == "ai_empty_response"

    rows = await db_session.execute(select(AIDraft))
    assert rows.scalars().all() == []
