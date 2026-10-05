"""Extra coverage for app.testing.service: work-item/requirement listing and
every error branch of the AI Draft lifecycle."""

import uuid

import httpx
import pytest
from fastapi import HTTPException

from app.ai.service import get_ai_service
from app.main import app
from app.models.test_case import TestCase as CaseModel
from app.models.test_case_draft import TestCaseDraft as DraftModel
from app.models.work_item import WorkItem
from app.testing.service import TestCaseService as CaseService


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


class _StubAI:
    """AI stub whose generate_test_cases returns a configurable payload."""

    def __init__(self, payload):
        self.payload = payload

    async def generate_test_cases(self, text, test_type="functional"):
        return self.payload


@pytest.fixture
def override_ai():
    def _install(payload):
        app.dependency_overrides[get_ai_service] = lambda: _StubAI(payload)

    yield _install
    app.dependency_overrides.pop(get_ai_service, None)


async def _seed_work_item(db_session, seed_project, seed_user, project=True):
    item = WorkItem(
        title="WI",
        project_id=seed_project.id if project else None,
        reporter_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    return item


@pytest.mark.asyncio
async def test_list_test_cases_filters_by_work_item(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        wi = await c.post("/api/v1/work-items/", json={"title": "WI", "project_id": pid})
        wi_id = wi.json()["id"]
        await c.post(
            "/api/v1/test-cases/",
            json={"project_id": pid, "work_item_id": wi_id, "title": "Linked"},
        )
        await c.post("/api/v1/test-cases/", json={"project_id": pid, "title": "Unlinked"})

        filtered = await c.get("/api/v1/test-cases/", params={"work_item_id": wi_id})

    assert filtered.status_code == 200
    titles = [tc["title"] for tc in filtered.json()]
    assert titles == ["Linked"]


@pytest.mark.asyncio
async def test_by_requirement_endpoint_and_service(
    db_session, app_client, seed_project, seed_user
):
    # JR-M08: requirements are requirement-kind work items.
    requirement = WorkItem(
        project_id=seed_project.id, title="Req", reporter_id=seed_user.id,
        type="story", requirement_kind="functional", revision=1,
    )
    db_session.add(requirement)
    await db_session.flush()
    await db_session.refresh(requirement)
    db_session.add(
        CaseModel(
            project_id=seed_project.id,
            work_item_id=requirement.id,
            title="Req case",
        )
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        found = await c.get(f"/api/v1/test-cases/by-requirement/{requirement.id}")
        missing = await c.get(f"/api/v1/test-cases/by-requirement/{uuid.uuid4()}")

    assert found.status_code == 200
    assert [tc["title"] for tc in found.json()] == ["Req case"]
    assert missing.status_code == 404

    service = CaseService(db_session)
    listed = await service.list_by_requirement(requirement.id)
    assert [tc.title for tc in listed] == ["Req case"]
    with pytest.raises(HTTPException) as raised:
        await service.list_by_requirement(uuid.uuid4())
    assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_generate_draft_missing_work_item_is_404(db_session, app_client, override_ai):
    override_ai({"test_cases": []})
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"work_item_id": str(uuid.uuid4()), "test_type": "functional"},
        )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_generate_draft_work_item_without_project_is_422(
    db_session, app_client, seed_project, seed_user, override_ai
):
    override_ai({"test_cases": []})
    item = await _seed_work_item(db_session, seed_project, seed_user, project=False)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"work_item_id": str(item.id), "test_type": "functional"},
        )
    assert r.status_code == 422
    assert r.json()["detail"] == "事项未关联项目"


@pytest.mark.asyncio
async def test_generate_draft_missing_requirement_is_404(db_session, app_client, override_ai):
    override_ai({"test_cases": []})
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": str(uuid.uuid4()), "test_type": "functional"},
        )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_generate_draft_rejects_non_dict_payload(
    db_session, app_client, seed_project, seed_user, override_ai
):
    # R6-F01: a non-object answer fails explicitly (502) and saves no draft;
    # it is never wrapped as {"raw_response": ...} in a reviewable draft.
    override_ai("纯文本回复，不是 JSON")
    item = await _seed_work_item(db_session, seed_project, seed_user)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"work_item_id": str(item.id), "test_type": "functional"},
        )
    assert r.status_code == 502, r.text
    assert r.json()["code"] == "ai_invalid_test_case_response"
    assert r.json()["raw_input_preserved"] is True


async def _seed_draft(db_session, seed_project, seed_user, payload, accepted=None):
    draft = DraftModel(
        project_id=seed_project.id,
        suggested_by=seed_user.id,
        test_type="functional",
        payload=payload,
        accepted=accepted,
    )
    db_session.add(draft)
    await db_session.flush()
    await db_session.refresh(draft)
    return draft


@pytest.mark.asyncio
async def test_adopt_and_reject_missing_draft_are_404(db_session, app_client):
    missing = str(uuid.uuid4())
    async with await _client(app_client) as c:
        adopt = await c.post(f"/api/v1/test-cases/drafts/{missing}/adopt")
        reject = await c.post(
            f"/api/v1/test-cases/drafts/{missing}/reject", json={"feedback": "x"}
        )
    assert adopt.status_code == 404
    assert reject.status_code == 404


@pytest.mark.asyncio
async def test_adopt_draft_without_cases_is_422(
    db_session, app_client, seed_project, seed_user
):
    draft = await _seed_draft(db_session, seed_project, seed_user, payload={})
    async with await _client(app_client) as c:
        r = await c.post(f"/api/v1/test-cases/drafts/{draft.id}/adopt")
    assert r.status_code == 422
    assert "没有可用的用例" in r.json()["detail"]


@pytest.mark.asyncio
async def test_adopt_draft_with_only_invalid_entries_is_422(
    db_session, app_client, seed_project, seed_user
):
    draft = await _seed_draft(
        db_session,
        seed_project,
        seed_user,
        payload={"test_cases": [{"steps": "no title here"}, "not-a-dict"]},
    )
    async with await _client(app_client) as c:
        r = await c.post(f"/api/v1/test-cases/drafts/{draft.id}/adopt")
    assert r.status_code == 422
    assert "没有合法的用例条目" in r.json()["detail"]


@pytest.mark.asyncio
async def test_reject_already_processed_draft_is_409(
    db_session, app_client, seed_project, seed_user
):
    adopted = await _seed_draft(
        db_session,
        seed_project,
        seed_user,
        payload={"test_cases": [{"title": "t"}]},
        accepted=True,
    )
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/test-cases/drafts/{adopted.id}/reject", json={"feedback": "late"}
        )
    assert r.status_code == 409
    assert "已被处理" in r.json()["detail"]
