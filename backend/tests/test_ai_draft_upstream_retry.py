"""R4-T02: draft endpoints retry a transient upstream 5xx exactly once."""

from __future__ import annotations

import json
from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.main import app
from app.models.ai_draft import AIDraft
from app.models.project_report import ProjectReport
from app.models.user import User
from app.core.deps import get_current_user


@pytest.fixture
def committed_api(app_client, db_session, seed_user):
    """Mirror production request commit/rollback boundaries for API calls."""
    original = app.dependency_overrides[get_db]
    user_id = seed_user.id

    async def request_db():
        try:
            yield db_session
            await db_session.commit()
        except Exception:
            await db_session.rollback()
            raise

    async def request_user():
        user = await db_session.get(User, user_id)
        assert user is not None
        return user

    app.dependency_overrides[get_db] = request_db
    app.dependency_overrides[get_current_user] = request_user
    yield app_client
    app.dependency_overrides[get_db] = original


class TransientUpstreamError(Exception):
    def __init__(self, status_code=503):
        super().__init__(f"upstream returned {status_code}")
        self.status_code = status_code


class FlakyUpstreamProvider(AIProvider):
    """Raise a transient 5xx for the first ``failures`` calls, then answer."""

    def __init__(self, failures: int, answer: str | dict):
        self.failures = failures
        self.answer = json.dumps(answer, ensure_ascii=False) if isinstance(answer, dict) else answer
        self.calls = 0

    async def chat_completion(self, messages, **kwargs):
        self.calls += 1
        if self.calls <= self.failures:
            raise TransientUpstreamError(503)
        return self.answer

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


TRIAGE_ANSWER = {
    "recommendations": [],
    "best_match": None,
    "suggested_type": "bug",
    "type_reason": "描述中包含可复现故障",
    "suggested_priority": "medium",
    "priority_reason": "未说明影响范围",
    "suggested_component_id": None,
    "component_reason": "未提及组件",
    "suggested_label_ids": [],
    "label_reason": "未提及标签",
    "suggested_parent_id": None,
    "parent_reason": "未提及父级",
}

REPORT_ANSWER = {
    "summary": "项目交付保持清晰。",
    "highlights": [],
    "risks": [],
    "next_steps": [],
}


async def _client(app_instance):
    return AsyncClient(transport=ASGITransport(app=app_instance), base_url="http://test")


@pytest.mark.asyncio
async def test_triage_draft_retries_transient_5xx_once_then_succeeds(
    committed_api, seed_project,
):
    """A single transient 5xx must not fail the request: retry once (R4-T02)."""
    provider = FlakyUpstreamProvider(failures=1, answer=TRIAGE_ANSWER)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(committed_api) as client:
        created = await client.post(
            "/api/v1/work-items/",
            json={"project_id": str(seed_project.id), "title": "登录请求失败", "type": "requirement"},
        )
        assert created.status_code == 201, created.text

        response = await client.post(f"/api/v1/work-items/{created.json()['id']}/ai/triage-drafts")

    assert response.status_code == 200, response.text
    assert provider.calls == 2


@pytest.mark.asyncio
async def test_triage_draft_reports_explicit_code_after_retry_still_fails(
    committed_api, db_session, seed_project,
):
    """After the single retry the failure must be explicit, input preserved."""
    provider = FlakyUpstreamProvider(failures=2, answer=TRIAGE_ANSWER)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(committed_api) as client:
        created = await client.post(
            "/api/v1/work-items/",
            json={"project_id": str(seed_project.id), "title": "登录请求失败", "type": "requirement"},
        )
        assert created.status_code == 201, created.text

        response = await client.post(f"/api/v1/work-items/{created.json()['id']}/ai/triage-drafts")

        assert response.status_code == 503, response.text
        body = response.json()
        assert body["code"] == "ai_upstream_unavailable"
        assert "暂时不可用" in body["message"]
        provider_calls_after_failure = provider.calls
        assert provider_calls_after_failure == 2
        assert await db_session.scalar(select(AIDraft.id)) is None
        unchanged = await client.get(f"/api/v1/work-items/{created.json()['id']}")
        assert unchanged.status_code == 200
        assert unchanged.json()["title"] == "登录请求失败"
    assert provider.calls == 2, "retry at most once"


@pytest.mark.asyncio
async def test_non_transient_upstream_error_is_not_retried(
    committed_api, seed_project,
):
    class HardFailureProvider(FlakyUpstreamProvider):
        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            raise RuntimeError("upstream provider exploded")

    provider = HardFailureProvider(failures=0, answer=TRIAGE_ANSWER)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(committed_api) as client:
        created = await client.post(
            "/api/v1/work-items/",
            json={"project_id": str(seed_project.id), "title": "登录请求失败", "type": "requirement"},
        )
        response = await client.post(f"/api/v1/work-items/{created.json()['id']}/ai/triage-drafts")
        # A non-transient crash is out of R4-T02 scope: it must NOT be retried.
        assert response.status_code == 500, response.text
    assert provider.calls == 1

class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


class _SessionFactory:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return _SessionContext(self.session)


@pytest.mark.asyncio
async def test_report_draft_retries_transient_5xx_once_then_succeeds(
    db_session, app_client, seed_project, monkeypatch,
):
    provider = FlakyUpstreamProvider(failures=1, answer=REPORT_ANSWER)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr(
        "app.ai.service.AIService", lambda: AIService(provider=provider)
    )

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text

        from app.execution.worker import run_worker_poll_once

        assert await run_worker_poll_once(_SessionFactory(db_session), "r-worker") == 1

    assert provider.calls == 2
    draft = (await db_session.execute(select(AIDraft))).scalar_one()
    assert draft.status == "pending"


@pytest.mark.asyncio
async def test_report_draft_reports_explicit_code_after_retry_still_fails(
    db_session, app_client, seed_project, monkeypatch,
):
    provider = FlakyUpstreamProvider(failures=2, answer=REPORT_ANSWER)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    monkeypatch.setattr(
        "app.ai.service.AIService", lambda: AIService(provider=provider)
    )

    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/ai/project-reports/drafts",
            json={
                "project_id": str(seed_project.id),
                "report_type": "daily",
                "date_from": date.today().isoformat(),
                "date_to": date.today().isoformat(),
            },
        )
        assert response.status_code == 202, response.text

        from app.execution.worker import run_worker_poll_once

        assert await run_worker_poll_once(_SessionFactory(db_session), "r-worker") == 1

    assert provider.calls == 2, "retry at most once"
    from app.models.execution_job import ExecutionJob

    job = (await db_session.execute(select(ExecutionJob))).scalar_one()
    assert job.status == "failed"
    assert job.error_code == "ai_report_draft_upstream_error"
    assert await db_session.scalar(select(ProjectReport.id)) is None
    assert await db_session.scalar(select(AIDraft.id)) is None
