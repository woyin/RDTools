"""AI router endpoint tests with mock provider override."""

import json

import pytest
from httpx import ASGITransport, AsyncClient

from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.main import app


class MockProvider(AIProvider):
    def __init__(self, response: str = '{"result": "mock"}'):
        self.response = response

    async def chat_completion(self, messages, **kwargs):
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


MOCK_JSON = json.dumps({"result": "ok", "data": "test"})
MOCK_PROVIDER = MockProvider(MOCK_JSON)


def _override_ai_service():
    return AIService(provider=MOCK_PROVIDER)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _setup_overrides(seed_user):
    """Override AI service and auth for every test in this module."""
    app.dependency_overrides[get_ai_service] = _override_ai_service
    yield
    app.dependency_overrides.pop(get_ai_service, None)


@pytest.mark.asyncio
async def test_parse_requirements_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/parse-requirements",
            json={"raw_text": "user login feature"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["result"] == "ok"


@pytest.mark.asyncio
async def test_analyze_requirement_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/analyze-requirement",
            json={"analysis_types": ["completeness"]},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_decompose_requirement_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/decompose-requirement",
            json={"strategy": "horizontal"},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_generate_stories_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/generate-stories",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_generate_test_plan_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/generate-test-plan",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_analyze_test_coverage_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/analyze-test-coverage",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_generate_acceptance_checklist_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/generate-acceptance-checklist",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_verify_acceptance_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/verify-acceptance",
            json={"acceptance_criteria": ["AC1"]},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_acceptance_report_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/acceptance-report",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_suggest_schedule_endpoint(db_session, app_client, seed_project, seed_user):

    from app.ai.service import AIService

    class _StubProvider(AIProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({"assignments": [], "risks": []})

        async def stream_completion(self, messages, **kwargs):
            yield ""

    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=_StubProvider())
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/suggest-schedule",
            json={"project_id": str(seed_project.id)},
        )
    assert resp.status_code == 200
    assert resp.json()["suggestion_id"]


@pytest.mark.asyncio
async def test_detect_risks_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/detect-risks",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_predict_completion_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/predict-completion",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_retrospective_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/retrospective",
            json={},
        )
    assert resp.status_code == 410


@pytest.mark.asyncio
async def test_daily_report_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/daily-report",
            json={"date": "2026-05-20"},
        )
    assert resp.status_code == 410


@pytest.mark.asyncio
async def test_weekly_report_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/weekly-report",
            json={"week_start": "2026-05-18"},
        )
    assert resp.status_code == 410


@pytest.mark.asyncio
async def test_analyze_dependencies_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/analyze-dependencies",
            json={},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_estimate_effort_endpoint(app_client):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/v1/ai/estimate-effort",
            json={"work_item": {"title": "Feature"}, "context": {"team_size": 5}},
        )
    assert resp.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "clarify", "split", "brainstorm", "generate-test-cases",
        "assess-release-readiness", "analyze-test-failure", "review-code",
        "plan-sprint", "suggest-automations", "link-code-to-requirements",
        "semantic-search", "stream",
    ],
)
async def test_ungoverned_ai_endpoints_are_retired(app_client, monkeypatch, path):
    def _forbidden():
        raise AssertionError("retired endpoint must not reach a provider")

    monkeypatch.setattr("app.ai.service.get_provider", _forbidden)
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/v1/ai/{path}",
            json={"requirement_text": "x", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert resp.status_code == 410
    assert resp.json()["detail"]["code"] == "endpoint_retired"
