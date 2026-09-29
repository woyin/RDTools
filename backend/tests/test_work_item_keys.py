"""JR-M01: project-scoped work item numbers and key resolution.

- Creation allocates ``{project.key}-{n}`` keys sequentially per project.
- ``GET /work-items/by-key/{key}`` resolves canonical keys and pre-move
  aliases; the response always carries the current canonical key.
- Project key changes are forbidden once items exist (409).
- Items without a project keep ``key = None``.
- Search matches an exact key (including moved-item aliases).
"""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.models.project import Project


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _item_payload(project_id: uuid.UUID | None = None, title: str = "编号事项") -> dict:
    payload: dict = {"title": title}
    if project_id is not None:
        payload["project_id"] = str(project_id)
    return payload


async def _create_item(
    client, project_id: uuid.UUID | None = None, title: str = "编号事项"
) -> dict:
    response = await client.post(
        "/api/v1/work-items", json=_item_payload(project_id, title)
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_created_items_get_sequential_project_scoped_keys(
    client, seed_project
):
    first = await _create_item(client, seed_project.id)
    second = await _create_item(client, seed_project.id)

    assert first["number"] == 1
    assert first["key"] == f"{seed_project.key}-1"
    assert first["canonical_key"] == f"{seed_project.key}-1"
    assert second["number"] == 2
    assert second["key"] == f"{seed_project.key}-2"


@pytest.mark.asyncio
async def test_by_key_resolves_the_canonical_key(client, seed_project):
    item = await _create_item(client, seed_project.id)

    response = await client.get(f"/api/v1/work-items/by-key/{item['key']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == item["id"]
    assert body["canonical_key"] == item["key"]


@pytest.mark.asyncio
async def test_by_key_unknown_key_returns_404(client, seed_project):
    response = await client.get(
        f"/api/v1/work-items/by-key/{seed_project.key}-999"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_cross_project_move_keeps_old_key_resolvable(
    client, db_session, seed_project, seed_user
):
    other = Project(
        name="Other Project",
        key=f"O{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(other)
    await db_session.flush()

    item = await _create_item(client, seed_project.id)
    old_key = item["key"]

    move = await client.put(
        f"/api/v1/work-items/{item['id']}", json={"project_id": str(other.id)}
    )
    assert move.status_code == 200, move.text
    moved = move.json()
    assert moved["project_id"] == str(other.id)
    assert moved["number"] == 1
    assert moved["key"] == f"{other.key}-1"
    assert moved["canonical_key"] == f"{other.key}-1"

    # The pre-move alias still resolves to the same item — canonical key
    # in the response is the current one, not the requested alias.
    alias = await client.get(f"/api/v1/work-items/by-key/{old_key}")
    assert alias.status_code == 200, alias.text
    assert alias.json()["id"] == item["id"]
    assert alias.json()["canonical_key"] == f"{other.key}-1"


@pytest.mark.asyncio
async def test_project_key_change_with_items_conflicts(client, seed_project):
    item = await _create_item(client, seed_project.id)
    assert item["key"] is not None

    response = await client.put(
        f"/api/v1/projects/{seed_project.id}", json={"key": "RENAMED"}
    )
    assert response.status_code == 409
    assert "禁止修改 key" in response.json()["detail"]


@pytest.mark.asyncio
async def test_project_key_change_without_items_is_allowed(client):
    created = await client.post(
        "/api/v1/projects",
        json={"name": "可改名项目", "key": f"R{uuid.uuid4().hex[:6].upper()}"},
    )
    assert created.status_code == 201, created.text
    project = created.json()

    renamed = await client.put(
        f"/api/v1/projects/{project['id']}", json={"key": "RENAMED"}
    )
    assert renamed.status_code == 200, renamed.text

    item = await _create_item(client, uuid.UUID(project["id"]))
    assert item["key"] == "RENAMED-1"


@pytest.mark.asyncio
async def test_work_item_without_project_has_no_key(client):
    item = await _create_item(client, None)
    assert item["number"] is None
    assert item["key"] is None
    assert item["canonical_key"] is None


@pytest.mark.asyncio
async def test_search_hits_an_exact_key(client, seed_project):
    title = f"精确键检索-{uuid.uuid4().hex[:6]}"
    item = await _create_item(client, seed_project.id, title)

    response = await client.get(
        "/api/v1/search/",
        params={
            "q": item["key"],
            "project_id": str(seed_project.id),
            "entity_types": "work_item",
        },
    )
    assert response.status_code == 200, response.text
    hits = [
        result
        for result in response.json()["results"]
        if result["entity_type"] == "work_item"
    ]
    assert [str(hit["entity_id"]) for hit in hits] == [item["id"]]
