"""Extra coverage tests for app/requirements/router.py.

Targets: tree listing, get (success + 404), update 404, delete (success +
404), PATCH status (success + 404), children endpoint, and the AI split /
clarify endpoints (with a stubbed AI service).
"""

import uuid

import httpx
import pytest

from app.ai.service import get_ai_service
from app.models.requirement import Requirement, RequirementStatus
from app.requirements.router import update_requirement


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


class StubAIService:
    async def split_requirement(self, text, req_type="feature"):
        return [{"title": "子需求 A"}, {"title": "子需求 B"}]

    async def clarify_requirement(self, text):
        return ["需要明确性能指标", "需要明确兼容性范围"]


async def _create_requirement(c, pid: str, **extra) -> str:
    payload = {"project_id": pid, "title": "需求", **extra}
    r = await c.post("/api/v1/requirements/", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.asyncio
async def test_list_requirements_tree(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        parent_id = await _create_requirement(c, pid, title="父需求")
        child_id = await _create_requirement(
            c, pid, title="子需求", parent_id=parent_id
        )

        r = await c.get(f"/api/v1/requirements/?project_id={pid}&tree=true")
        assert r.status_code == 200, r.text
        tree = r.json()
        roots = [n for n in tree if n["id"] == parent_id]
        assert len(roots) == 1
        assert [ch["id"] for ch in roots[0]["children"]] == [child_id]


@pytest.mark.asyncio
async def test_get_requirement_success_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        rid = await _create_requirement(c, pid, title="可获取需求")
        r = await c.get(f"/api/v1/requirements/{rid}")
        assert r.status_code == 200
        assert r.json()["title"] == "可获取需求"

        r = await c.get(f"/api/v1/requirements/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_requirement_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.put(
            f"/api/v1/requirements/{uuid.uuid4()}", json={"title": "不存在"}
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_requirement_success_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        rid = await _create_requirement(c, pid, title="待删除需求")
        r = await c.delete(f"/api/v1/requirements/{rid}")
        assert r.status_code == 204

        r = await c.delete(f"/api/v1/requirements/{rid}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_patch_status_success_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        rid = await _create_requirement(c, pid, title="状态流转需求")
        r = await c.patch(
            f"/api/v1/requirements/{rid}/status", json={"status": "under_review"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "under_review"

        r = await c.patch(
            f"/api/v1/requirements/{uuid.uuid4()}/status",
            json={"status": "under_review"},
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_children_endpoint_success_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        parent_id = await _create_requirement(c, pid, title="父")
        child_id = await _create_requirement(c, pid, title="子", parent_id=parent_id)

        r = await c.get(f"/api/v1/requirements/{parent_id}/children")
        assert r.status_code == 200
        assert [row["id"] for row in r.json()] == [child_id]

        r = await c.get(f"/api/v1/requirements/{uuid.uuid4()}/children")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_split_and_clarify_with_stub_ai(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    app_client.dependency_overrides[get_ai_service] = lambda: StubAIService()
    try:
        async with await _client(app_client) as c:
            rid = await _create_requirement(
                c, pid, title="AI 需求", description="拆分与澄清"
            )

            r = await c.post(f"/api/v1/requirements/{rid}/split")
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["requirement_id"] == rid
            assert len(body["suggestions"]) == 2

            r = await c.post(f"/api/v1/requirements/{rid}/clarify")
            assert r.status_code == 200, r.text
            assert len(r.json()["suggestions"]) == 2

            r = await c.post(f"/api/v1/requirements/{uuid.uuid4()}/split")
            assert r.status_code == 404

            r = await c.post(f"/api/v1/requirements/{uuid.uuid4()}/clarify")
            assert r.status_code == 404
    finally:
        app_client.dependency_overrides.pop(get_ai_service, None)


class _StatusUpdateStub:
    """Mimics an update payload that carries a status field.

    RequirementUpdate (the real API schema) intentionally has no ``status``
    attribute, so the defensive status branch in ``update_requirement`` can
    only be exercised by calling the endpoint function directly.
    """

    def model_dump(self, exclude_unset: bool = False):
        return {"status": RequirementStatus.approved}


@pytest.mark.asyncio
async def test_update_requirement_status_branch_direct(
    db_session, seed_user, seed_project
):
    requirement = Requirement(
        project_id=seed_project.id,
        title="状态分支需求",
        reporter_id=seed_user.id,
    )
    db_session.add(requirement)
    await db_session.flush()
    await db_session.refresh(requirement)

    updated = await update_requirement(
        requirement.id, _StatusUpdateStub(), db_session, seed_user
    )
    assert updated.status == RequirementStatus.approved.value
