"""AI Draft lifecycle tests: test case draft generate/adopt/reject and
test run summary draft/adoption."""

import json

import pytest
from httpx import ASGITransport, AsyncClient

from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.main import app

GENERATED = {
    "test_cases": [
        {"title": "登录-正常流程", "steps": "1. 输入账号密码\n2. 提交", "expected": "登录成功"},
        {"title": "登录-密码错误", "steps": "1. 输入错误密码\n2. 提交", "expected": "提示失败"},
        {"steps": "无标题的无效条目，应被跳过"},
    ]
}


class MockProvider(AIProvider):
    def __init__(self, response: str):
        self.response = response

    async def chat_completion(self, messages, **kwargs):
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


def _override_ai_service(response: str):
    return lambda: AIService(provider=MockProvider(response))


@pytest.fixture
def ai_overrides(seed_user):
    app.dependency_overrides[get_ai_service] = _override_ai_service(json.dumps(GENERATED))
    yield
    app.dependency_overrides.pop(get_ai_service, None)


async def _client(app_instance):
    transport = ASGITransport(app=app_instance)
    return AsyncClient(transport=transport, base_url="http://testserver")


async def _create_requirement(client, project_id: str, title: str = "登录功能") -> str:
    r = await client.post(
        "/api/v1/requirements/",
        json={"project_id": project_id, "title": title, "description": "用户登录"},
    )
    assert r.status_code in (200, 201)
    return r.json()["id"]


@pytest.mark.asyncio
async def test_generate_draft_persists_payload(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        req_id = await _create_requirement(c, pid)

        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": req_id, "test_type": "functional"},
        )
        assert r.status_code == 201
        body = r.json()
        assert body["accepted"] is None
        assert body["project_id"] == pid
        assert len(body["payload"]["test_cases"]) == 3

        r = await c.get(f"/api/v1/test-cases/drafts?project_id={pid}")
        assert r.status_code == 200
        assert len(r.json()) == 1


@pytest.mark.asyncio
async def test_generate_draft_from_work_item(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/", json={"title": "登录事项", "project_id": pid}
        )
        wi_id = r.json()["id"]

        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"work_item_id": wi_id, "test_type": "functional"},
        )
        assert r.status_code == 201
        assert r.json()["work_item_id"] == wi_id


@pytest.mark.asyncio
async def test_generate_draft_requires_source(db_session, app_client, seed_project, ai_overrides):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-cases/drafts/generate", json={"test_type": "functional"}
        )
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_adopt_draft_creates_formal_cases(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        req_id = await _create_requirement(c, pid)
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": req_id, "test_type": "functional"},
        )
        draft_id = r.json()["id"]

        r = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert r.status_code == 200
        adopted_ids = r.json()["adopted_case_ids"]
        # The entry without a title is skipped.
        assert len(adopted_ids) == 2

        r = await c.get(f"/api/v1/test-cases/?project_id={pid}")
        assert r.status_code == 200
        cases = {tc["id"]: tc for tc in r.json()}
        for case_id in adopted_ids:
            assert cases[case_id]["ai_generated"] is True
            assert cases[case_id]["status"] == "ready"
            assert cases[case_id]["requirement_id"] == req_id

        # Pending list is empty after adoption.
        r = await c.get(f"/api/v1/test-cases/drafts?project_id={pid}")
        assert r.json() == []

        # Double adoption is rejected.
        r = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert r.status_code == 409


@pytest.mark.asyncio
async def test_reject_draft_records_feedback(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        req_id = await _create_requirement(c, pid)
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": req_id},
        )
        draft_id = r.json()["id"]

        r = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/reject",
            json={"feedback": "覆盖不足"},
        )
        assert r.status_code == 200
        assert r.json()["accepted"] is False
        assert r.json()["feedback"] == "覆盖不足"

        r = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert r.status_code == 409

        # No formal cases were created.
        r = await c.get(f"/api/v1/test-cases/?project_id={pid}")
        assert r.json() == []


@pytest.mark.asyncio
async def test_run_summary_is_draft_until_adopted(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    app.dependency_overrides[get_ai_service] = _override_ai_service("质量摘要：全部通过。")
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-runs/", json={"project_id": pid, "name": "Summary Run"}
        )
        run_id = r.json()["id"]

        r = await c.post(f"/api/v1/test-runs/{run_id}/summary", json={})
        assert r.status_code == 200
        assert r.json()["summary"] == "质量摘要：全部通过。"
        assert r.json()["adopted"] is False

        # Draft was not written to the run.
        r = await c.get(f"/api/v1/test-runs/{run_id}")
        assert r.json()["summary"] is None

        r = await c.post(
            f"/api/v1/test-runs/{run_id}/summary/adopt",
            json={"summary": "质量摘要：全部通过。"},
        )
        assert r.status_code == 200

        r = await c.get(f"/api/v1/test-runs/{run_id}")
        assert r.json()["summary"] == "质量摘要：全部通过。"
