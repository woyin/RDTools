"""JR-M03: project-scoped work item labels.

- Create/update with ``labels`` get-or-creates project labels
  case-insensitively (first casing wins) and uses replace-all semantics.
- Labels are project-scoped: the same name in another project is a
  separate row.
- ``GET /work-items?labels=`` filters items carrying any given label.
- The response exposes ``labels`` as name strings; ``tags`` stays for one
  deprecation version.
"""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.models.label import Label
from app.models.project import Project


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _create_item(
    client, project_id: uuid.UUID | None = None, **overrides
) -> dict:
    payload: dict = {"title": "标签事项"}
    if project_id is not None:
        payload["project_id"] = str(project_id)
    payload.update(overrides)
    response = await client.post("/api/v1/work-items", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_create_with_labels_persists_names(client, seed_project):
    item = await _create_item(
        client, seed_project.id, labels=["后端", "基础设施"]
    )
    assert set(item["labels"]) == {"基础设施", "后端"}
    assert item["tags"] is None  # tags untouched on the new path


@pytest.mark.asyncio
async def test_label_names_are_case_insensitively_deduplicated(
    client, seed_project, db_session
):
    first = await _create_item(client, seed_project.id, labels=["API", "api"])
    assert first["labels"] == ["API"]  # first casing wins, one row

    second = await _create_item(client, seed_project.id, labels=["api"])
    assert second["labels"] == ["API"]  # reuses the existing row

    rows = (
        (
            await db_session.execute(
                select(Label).where(
                    Label.project_id == seed_project.id, Label.name_lower == "api"
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_update_labels_replaces_the_whole_set(client, seed_project):
    item = await _create_item(client, seed_project.id, labels=["a", "b"])

    updated = await client.put(
        f"/api/v1/work-items/{item['id']}", json={"labels": ["b", "c"]}
    )
    assert updated.status_code == 200, updated.text
    assert sorted(updated.json()["labels"]) == ["b", "c"]


@pytest.mark.asyncio
async def test_labels_without_project_are_ignored(client):
    item = await _create_item(client, None, labels=["孤儿标签"])
    assert item["labels"] == []


@pytest.mark.asyncio
async def test_same_name_in_different_projects_is_separate(
    client, seed_project, db_session
):
    other = Project(
        name="Other Project",
        key=f"Q{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_project.owner_id,
    )
    db_session.add(other)
    await db_session.flush()

    await _create_item(client, seed_project.id, labels=["共享"])
    item = await _create_item(client, other.id, labels=["共享"])

    rows = (
        (await db_session.execute(select(Label).where(Label.name_lower == "共享")))
        .scalars()
        .all()
    )
    assert len(rows) == 2
    assert item["labels"] == ["共享"]


@pytest.mark.asyncio
async def test_filter_items_by_label(client, seed_project):
    tagged = await _create_item(client, seed_project.id, labels=["前端"])
    await _create_item(client, seed_project.id, labels=["后端"])

    response = await client.get(
        "/api/v1/work-items", params={"project_id": str(seed_project.id), "labels": "前端"}
    )
    assert response.status_code == 200, response.text
    ids = {entry["id"] for entry in response.json()}
    assert ids == {tagged["id"]}


@pytest.mark.asyncio
async def test_label_filter_is_case_insensitive_and_supports_any_match(
    client, seed_project
):
    await _create_item(client, seed_project.id, labels=["Frontend"])
    await _create_item(client, seed_project.id, labels=["后端"])

    response = await client.get(
        "/api/v1/work-items",
        params={"project_id": str(seed_project.id), "labels": "FRONTEND,后端"},
    )
    assert response.status_code == 200, response.text
    labels = {
        tuple(entry["labels"]) for entry in response.json()
    }
    assert labels == {("Frontend",), ("后端",)}


@pytest.mark.asyncio
async def test_empty_label_entries_are_skipped(client, seed_project):
    item = await _create_item(client, seed_project.id, labels=["", "  ", "有效"])
    assert item["labels"] == ["有效"]
