"""Extra coverage for app.releases router and service.

The AI service is stubbed (dependency override / fake object) so no provider
network calls happen.
"""

import uuid

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException

from app.ai.service import get_ai_service
from app.main import app
from app.models.release import ReleaseStatus
from app.models.work_item import WorkItem
from app.releases.schemas import (
    ReleaseCreate,
    ReleaseItemCreate,
    ReleaseItemUpdate,
    ReleaseNotesDraftRequest,
    ReleaseUpdate,
)
from app.releases.service import ReleaseService

REL_API = "/api/v1/releases"


# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------


class FakeAIService:
    """Stub AI service for draft_release_notes."""

    def __init__(self, notes: str | None = None, exc: Exception | None = None):
        self.notes = notes
        self.exc = exc
        self.contexts: list[str] = []

    async def draft_release_notes(self, context: str) -> str:
        self.contexts.append(context)
        if self.exc is not None:
            raise self.exc
        return self.notes


@pytest_asyncio.fixture
async def client(app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest_asyncio.fixture
async def release_row(db_session, seed_project):
    service = ReleaseService(db_session)
    return await service.create_release(
        ReleaseCreate(project_id=seed_project.id, name="v1", version="1.0.0")
    )


async def _make_work_item(db_session, title: str) -> WorkItem:
    wi = WorkItem(title=title)
    db_session.add(wi)
    await db_session.flush()
    await db_session.refresh(wi)
    return wi


# ---------------------------------------------------------------------------
# Service: update_release status transitions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_release_status_transition(db_session, seed_project, seed_user):
    service = ReleaseService(db_session)
    release = await service.create_release(
        ReleaseCreate(project_id=seed_project.id, name="R", version="1.0")
    )
    updated = await service.update_release(
        release.id, ReleaseUpdate(status=ReleaseStatus.in_progress), seed_user
    )
    assert updated.status == ReleaseStatus.in_progress.value


@pytest.mark.asyncio
async def test_update_release_status_ready_triggers_release_ready_automation(
    db_session, seed_project, seed_user, monkeypatch
):
    service = ReleaseService(db_session)
    release = await service.create_release(
        ReleaseCreate(project_id=seed_project.id, name="R2", version="2.0")
    )

    triggers = []

    async def fake_trigger(db, project_id, trigger, payload, actor_id=None):
        triggers.append(trigger)
        return []

    import app.releases.service as releases_service_module

    monkeypatch.setattr(releases_service_module, "trigger_automations", fake_trigger)

    updated = await service.update_release(
        release.id, ReleaseUpdate(status=ReleaseStatus.ready), seed_user
    )
    assert updated.status == ReleaseStatus.ready.value
    assert triggers == ["status_changed", "release_ready"]


@pytest.mark.asyncio
async def test_update_release_without_status_skips_workflow(db_session, seed_project, seed_user):
    service = ReleaseService(db_session)
    release = await service.create_release(
        ReleaseCreate(project_id=seed_project.id, name="R3", version="3.0")
    )
    updated = await service.update_release(
        release.id, ReleaseUpdate(description="desc only"), seed_user
    )
    assert updated.description == "desc only"
    assert updated.status == ReleaseStatus.planning.value


# ---------------------------------------------------------------------------
# Service: release items
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_release_item_plain(db_session, release_row):
    service = ReleaseService(db_session)
    item = await service.create_release_item(
        release_row.id, ReleaseItemCreate(title="Manual item", notes="n")
    )
    assert item.title == "Manual item"
    assert item.release_id == release_row.id


@pytest.mark.asyncio
async def test_create_release_item_inherits_work_item_title(db_session, release_row):
    wi = await _make_work_item(db_session, "Work item title")
    service = ReleaseService(db_session)
    item = await service.create_release_item(
        release_row.id, ReleaseItemCreate(title="", work_item_id=wi.id)
    )
    assert item.title == "Work item title"
    assert item.work_item_id == wi.id


@pytest.mark.asyncio
async def test_create_release_item_explicit_title_kept(db_session, release_row):
    wi = await _make_work_item(db_session, "Other title")
    service = ReleaseService(db_session)
    item = await service.create_release_item(
        release_row.id, ReleaseItemCreate(title="Explicit", work_item_id=wi.id)
    )
    assert item.title == "Explicit"


@pytest.mark.asyncio
async def test_create_release_item_missing_work_item(db_session, release_row):
    service = ReleaseService(db_session)
    with pytest.raises(HTTPException) as exc:
        await service.create_release_item(
            release_row.id,
            ReleaseItemCreate(title="x", work_item_id=uuid.uuid4()),
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_update_release_item(db_session, release_row):
    service = ReleaseService(db_session)
    item = await service.create_release_item(
        release_row.id, ReleaseItemCreate(title="To update")
    )
    updated = await service.update_release_item(
        release_row.id,
        item.id,
        ReleaseItemUpdate(title="Updated", status="verified", risk="low"),
    )
    assert updated.title == "Updated"
    assert updated.status == "verified"
    assert updated.risk == "low"


@pytest.mark.asyncio
async def test_update_release_item_not_found(db_session, release_row):
    service = ReleaseService(db_session)
    with pytest.raises(HTTPException) as exc:
        await service.update_release_item(
            release_row.id, uuid.uuid4(), ReleaseItemUpdate(title="x")
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_delete_release_item(db_session, release_row):
    service = ReleaseService(db_session)
    item = await service.create_release_item(
        release_row.id, ReleaseItemCreate(title="To delete")
    )
    await service.delete_release_item(release_row.id, item.id)
    assert await service.list_release_items(release_row.id) == []


@pytest.mark.asyncio
async def test_delete_release_item_not_found(db_session, release_row):
    service = ReleaseService(db_session)
    with pytest.raises(HTTPException) as exc:
        await service.delete_release_item(release_row.id, uuid.uuid4())
    assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# Service: draft_release_notes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_draft_release_notes_ai_success(db_session, seed_project):
    service = ReleaseService(db_session)
    release = await service.create_release(
        ReleaseCreate(
            project_id=seed_project.id,
            name="Big",
            version="9.9",
            risk_summary="Some risk",
        )
    )
    await service.create_release_item(
        release.id, ReleaseItemCreate(title="Item A", notes="note", risk="risky")
    )

    ai = FakeAIService(notes="# Generated")
    data = ReleaseNotesDraftRequest(extra_notes="extra info")
    notes, updated_release = await service.draft_release_notes(release.id, data, ai)

    assert notes == "# Generated"
    assert updated_release.release_notes == "# Generated"
    context = ai.contexts[0]
    assert "风险摘要：Some risk" in context
    assert "验证状态" in context
    assert "补充说明：extra info" in context
    assert "- Item A | 状态：planned | 风险：risky | 备注：note" in context


@pytest.mark.asyncio
async def test_draft_release_notes_minimal_options(db_session, seed_project):
    service = ReleaseService(db_session)
    release = await service.create_release(
        ReleaseCreate(
            project_id=seed_project.id,
            name="Small",
            version="0.1",
            release_notes="existing notes",
        )
    )
    ai = FakeAIService(notes="ok")
    data = ReleaseNotesDraftRequest(include_risks=False, include_test_status=False)
    notes, _ = await service.draft_release_notes(release.id, data, ai)
    assert notes == "ok"
    context = ai.contexts[0]
    assert "现有发布说明：existing notes" in context
    assert "风险摘要" not in context
    assert "验证状态" not in context
    assert "补充说明" not in context


@pytest.mark.asyncio
async def test_draft_release_notes_ai_failure_is_explicit_and_writes_nothing(
    db_session, seed_project
):
    """R6-F01: a model failure propagates and no template is persisted."""
    service = ReleaseService(db_session)
    release = await service.create_release(
        ReleaseCreate(
            project_id=seed_project.id,
            name="Fallback",
            version="1.1",
            description="A description",
        )
    )
    await service.create_release_item(
        release.id, ReleaseItemCreate(title="Item B")
    )

    ai = FakeAIService(exc=RuntimeError("provider down"))
    with pytest.raises(RuntimeError, match="provider down"):
        await service.draft_release_notes(
            release.id, ReleaseNotesDraftRequest(), ai
        )

    persisted = await service._crud.get(release.id)
    assert persisted.release_notes is None


@pytest.mark.asyncio
async def test_draft_release_notes_never_falls_back_to_risk_summary(
    db_session, seed_project
):
    """R6-F01: the former deterministic template is no longer persisted."""
    service = ReleaseService(db_session)
    release = await service.create_release(
        ReleaseCreate(
            project_id=seed_project.id,
            name="Risky",
            version="2.2",
            risk_summary="Known risks here",
        )
    )
    ai = FakeAIService(exc=RuntimeError("boom"))
    with pytest.raises(RuntimeError, match="boom"):
        await service.draft_release_notes(
            release.id, ReleaseNotesDraftRequest(), ai
        )
    persisted = await service._crud.get(release.id)
    assert persisted.release_notes is None


# ---------------------------------------------------------------------------
# Router: release item endpoints
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_release_items_crud_flow(client, seed_project):
    pid = str(seed_project.id)
    r = await client.post(
        f"{REL_API}/", json={"project_id": pid, "name": "v5", "version": "5.0"}
    )
    assert r.status_code == 201
    rid = r.json()["id"]

    r = await client.get(f"{REL_API}/{rid}/items")
    assert r.status_code == 200
    assert r.json() == []

    r = await client.post(
        f"{REL_API}/{rid}/items",
        json={"title": "Ship feature", "notes": "done"},
    )
    assert r.status_code == 201
    item = r.json()
    assert item["title"] == "Ship feature"
    item_id = item["id"]

    r = await client.get(f"{REL_API}/{rid}/items")
    assert [i["id"] for i in r.json()] == [item_id]

    r = await client.put(
        f"{REL_API}/{rid}/items/{item_id}",
        json={"status": "verified", "risk": "none"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "verified"
    assert r.json()["risk"] == "none"

    r = await client.delete(f"{REL_API}/{rid}/items/{item_id}")
    assert r.status_code == 204

    r = await client.get(f"{REL_API}/{rid}/items")
    assert r.json() == []


@pytest.mark.asyncio
async def test_release_item_endpoints_not_found(client):
    fake_release = uuid.uuid4()
    fake_item = uuid.uuid4()

    r = await client.get(f"{REL_API}/{fake_release}/items")
    assert r.status_code == 404

    r = await client.post(f"{REL_API}/{fake_release}/items", json={"title": "x"})
    assert r.status_code == 404

    r = await client.put(f"{REL_API}/{fake_release}/items/{fake_item}", json={"title": "x"})
    assert r.status_code == 404

    r = await client.delete(f"{REL_API}/{fake_release}/items/{fake_item}")
    assert r.status_code == 404

    r = await client.post(f"{REL_API}/{fake_release}/notes/draft", json={})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Router: notes draft endpoint with overridden AI service
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_draft_release_notes_endpoint(client, seed_project):
    app.dependency_overrides[get_ai_service] = lambda: FakeAIService(notes="# Drafted")

    r = await client.post(
        f"{REL_API}/", json={"project_id": str(seed_project.id), "name": "vN", "version": "1.0"}
    )
    assert r.status_code == 201
    rid = r.json()["id"]

    r = await client.post(f"{REL_API}/{rid}/notes/draft", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["release_id"] == rid
    assert body["notes"] == "# Drafted"
    assert body["draft"] == "# Drafted"
