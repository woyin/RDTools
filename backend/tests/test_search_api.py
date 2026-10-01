"""Tests for Global Search API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.models.comment import Comment
from app.models.project import Project
from app.models.work_item import WorkItem


@pytest_asyncio.fixture
async def client(app_client, seed_project):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test", params={"project_id": str(seed_project.id)}) as c:
        yield c


@pytest_asyncio.fixture
async def seed_work_items(db_session, seed_project):
    items = [
        WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="Login bug fix",
                 description="Fix the login timeout issue", type="bug", status="in_progress"),
        WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="Add search feature",
                 description="Implement full-text search across all entities", type="requirement"),
        WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="Performance optimization",
                 description="Optimize database queries for better performance", type="task"),
    ]
    for item in items:
        db_session.add(item)
    await db_session.flush()
    return items


@pytest.mark.asyncio
class TestGlobalSearch:
    async def test_search_by_title(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "Login"})
        assert res.status_code == 200
        data = res.json()
        assert data["total"] >= 1
        assert any("Login" in r["title"] for r in data["results"])

    async def test_search_by_description(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "full-text"})
        assert res.status_code == 200
        assert res.json()["total"] >= 1

    async def test_search_no_results(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "nonexistent12345"})
        assert res.status_code == 200
        assert res.json()["total"] == 0

    async def test_search_with_entity_filter(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "search", "entity_types": "work_item"})
        assert res.status_code == 200
        for r in res.json()["results"]:
            assert r["entity_type"] == "work_item"

    async def test_quick_search(self, client, seed_work_items):
        res = await client.get("/api/v1/search/quick", params={"q": "Login"})
        assert res.status_code == 200
        assert isinstance(res.json(), list)

    async def test_search_empty_query_rejected(self, client):
        res = await client.get("/api/v1/search", params={"q": ""})
        assert res.status_code == 422

    async def test_search_case_insensitive(self, client, seed_work_items):
        res1 = await client.get("/api/v1/search", params={"q": "login"})
        res2 = await client.get("/api/v1/search", params={"q": "LOGIN"})
        assert res1.json()["total"] == res2.json()["total"]

    async def test_comment_search_does_not_return_another_projects_comments(
        self, client, db_session, seed_user, seed_project,
    ):
        other_project = Project(
            name="Another project",
            key=f"O{uuid.uuid4().hex[:8].upper()}",
            owner_id=seed_user.id,
        )
        db_session.add(other_project)
        visible_item = WorkItem(
            project_id=seed_project.id,
            reporter_id=seed_user.id,
            title="Visible comment target",
        )
        hidden_item = WorkItem(
            project_id=other_project.id,
            reporter_id=seed_user.id,
            title="Hidden comment target",
        )
        db_session.add_all([visible_item, hidden_item])
        await db_session.flush()
        visible_comment = Comment(
            entity_type="work_item",
            entity_id=visible_item.id,
            author_id=seed_user.id,
            content="project-isolated comment sentinel",
        )
        db_session.add(visible_comment)
        db_session.add(Comment(
            entity_type="work_item",
            entity_id=hidden_item.id,
            author_id=seed_user.id,
            content="project-isolated comment sentinel",
        ))
        await db_session.flush()

        response = await client.get(
            "/api/v1/search",
            params={"q": "project-isolated comment sentinel", "entity_types": "comment"},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert [row["entity_id"] for row in body["results"]] == [str(visible_comment.id)]
        assert body["results"][0]["project_id"] == str(seed_project.id)


@pytest.mark.asyncio
class TestAIAssistedSearch:
    async def test_nl_query(self, client, seed_project, monkeypatch):
        async def fake_parse(self, query, entities=""):
            return {"rql": "statusCategory = in_progress", "explanation": query, "confidence": 0.9}

        monkeypatch.setattr("app.ai.service.AIService.parse_nl_query", fake_parse)
        res = await client.post("/api/v1/search/nl-query", json={
            "query": "进行中的事项", "project_id": str(seed_project.id),
        })
        assert res.status_code == 200
        assert res.json()["status"] == "success"
        assert res.json()["data"]["rql"] == f"(statusCategory = in_progress) AND project = '{seed_project.key}'"
        assert res.json()["data"]["total"] == 0

    async def test_nl_query_rejects_invalid_rql_without_execution(self, client, seed_project, monkeypatch):
        async def fake_parse(self, query, entities=""):
            return {"rql": "status = done; DROP TABLE work_items"}

        monkeypatch.setattr("app.ai.service.AIService.parse_nl_query", fake_parse)
        res = await client.post("/api/v1/search/nl-query", json={
            "query": "全部事项", "project_id": str(seed_project.id),
        })
        assert res.status_code == 422
        assert res.json()["detail"]["code"] == "ai_invalid_rql"

    async def test_suggest_filters(self, client, monkeypatch):
        async def fake_suggest(self, query_context):
            return {"suggestions": ["status=in_progress"]}

        monkeypatch.setattr("app.ai.service.AIService.suggest_filters", fake_suggest)
        res = await client.post("/api/v1/search/suggest-filters", json={"query_context": "性能相关"})
        assert res.status_code == 200
        assert res.json()["status"] == "success"

    async def test_explain_results(self, client, monkeypatch):
        async def fake_explain(self, query, results_json):
            return "共找到 1 条结果"

        monkeypatch.setattr(
            "app.ai.service.AIService.explain_search_results", fake_explain
        )
        res = await client.post(
            "/api/v1/search/explain-results",
            json={"query": "Login", "results": [{"title": "Login bug fix"}]},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "success"
