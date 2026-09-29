"""JR-M03: story points and resolution planning fields.

- ``story_points`` rejects negative values on create and update (>= 0).
- Entering a done-class status without an explicit resolution defaults to
  ``done``; an explicit resolution wins.
- Leaving the done class always clears the resolution (an explicit value
  sent alongside a leaving transition is dropped).
- The rules hold on both the field-update path and the dedicated status
  transition endpoint.
"""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.workflow import WorkflowEntityType, WorkflowTransition


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _seed_reopen_transition(db_session: AsyncSession, project: Project) -> None:
    """Allow done -> in_progress so tests can leave the done class.

    The fixed workflow routes done only to closed (terminal), so reopening
    needs a project-scoped configured transition; other pairs keep falling
    back to the fixed table.
    """

    db_session.add(
        WorkflowTransition(
            project_id=project.id,
            entity_type=WorkflowEntityType.work_item.value,
            name="重新打开事项",
            from_status="done",
            to_status="in_progress",
        )
    )
    await db_session.flush()


async def _walk_to_done(client, item_id: str) -> dict:
    """needs_triage -> in_progress -> needs_validation -> done."""

    for status in ("in_progress", "needs_validation", "done"):
        response = await client.patch(
            f"/api/v1/work-items/{item_id}/status", json={"status": status}
        )
        assert response.status_code == 200, response.text
    return response.json()


async def _create_item(
    client, project_id: uuid.UUID | None = None, **overrides
) -> dict:
    payload: dict = {"title": "规划字段事项"}
    if project_id is not None:
        payload["project_id"] = str(project_id)
    payload.update(overrides)
    response = await client.post("/api/v1/work-items", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_negative_story_points_are_rejected_on_create(client, seed_project):
    response = await client.post(
        "/api/v1/work-items",
        json={"title": "负数点数", "project_id": str(seed_project.id), "story_points": -1},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_negative_story_points_are_rejected_on_update(client, seed_project):
    item = await _create_item(client, seed_project.id)
    response = await client.put(
        f"/api/v1/work-items/{item['id']}", json={"story_points": -0.5}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_zero_and_fractional_story_points_are_accepted(client, seed_project):
    item = await _create_item(
        client, seed_project.id, story_points=0, resolution=None
    )
    assert item["story_points"] == 0
    updated = await client.put(
        f"/api/v1/work-items/{item['id']}", json={"story_points": 2.5}
    )
    assert updated.status_code == 200
    assert updated.json()["story_points"] == 2.5


@pytest.mark.asyncio
async def test_entering_done_defaults_resolution_to_done(client, seed_project):
    item = await _create_item(client, seed_project.id)
    assert item["resolution"] is None

    body = await _walk_to_done(client, item["id"])
    assert body["status"] == "done"
    assert body["resolution"] == "done"


@pytest.mark.asyncio
async def test_explicit_resolution_wins_when_entering_done(client, seed_project):
    item = await _create_item(client, seed_project.id)
    for status in ("in_progress", "needs_validation"):
        response = await client.patch(
            f"/api/v1/work-items/{item['id']}/status", json={"status": status}
        )
        assert response.status_code == 200, response.text
    response = await client.put(
        f"/api/v1/work-items/{item['id']}",
        json={"status": "done", "resolution": "wont_do"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "done"
    assert body["resolution"] == "wont_do"


@pytest.mark.asyncio
async def test_leaving_done_clears_resolution(
    client, seed_project, db_session
):
    await _seed_reopen_transition(db_session, seed_project)
    item = await _create_item(client, seed_project.id)
    done = await _walk_to_done(client, item["id"])
    assert done["resolution"] == "done"

    reopened = await client.patch(
        f"/api/v1/work-items/{item['id']}/status", json={"status": "in_progress"}
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["resolution"] is None


@pytest.mark.asyncio
async def test_explicit_resolution_is_dropped_when_leaving_done(
    client, seed_project, db_session
):
    await _seed_reopen_transition(db_session, seed_project)
    item = await _create_item(client, seed_project.id)
    done = await _walk_to_done(client, item["id"])
    assert done["resolution"] == "done"

    reopened = await client.put(
        f"/api/v1/work-items/{item['id']}",
        json={"status": "in_progress", "resolution": "duplicate"},
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["resolution"] is None


@pytest.mark.asyncio
async def test_resolution_survives_done_to_closed(client, seed_project):
    item = await _create_item(client, seed_project.id)
    await _walk_to_done(client, item["id"])
    # An explicit resolution set on the way in survives done -> closed.
    done_detail = await client.get(f"/api/v1/work-items/{item['id']}")
    assert done_detail.json()["resolution"] == "done"

    closed = await client.patch(
        f"/api/v1/work-items/{item['id']}/status", json={"status": "closed"}
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["resolution"] == "done"


@pytest.mark.asyncio
async def test_creating_done_item_defaults_resolution(client, seed_project):
    item = await _create_item(client, seed_project.id, status="done")
    assert item["status"] == "done"
    assert item["resolution"] == "done"
