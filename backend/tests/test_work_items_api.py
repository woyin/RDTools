"""Work items API tests: CRUD, import, status transitions."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_work_item_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Task 1", "project_id": pid, "type": "task",
        })
        assert r.status_code == 201
        wfid = r.json()["id"]

        r = await c.get(f"/api/v1/work-items/?project_id={pid}")
        assert r.status_code == 200
        assert any(wi["id"] == wfid for wi in r.json())

        r = await c.get(f"/api/v1/work-items/{wfid}")
        assert r.status_code == 200
        assert r.json()["title"] == "Task 1"

        r = await c.put(f"/api/v1/work-items/{wfid}", json={"title": "Updated"})
        assert r.status_code == 200
        assert r.json()["title"] == "Updated"


@pytest.mark.asyncio
async def test_work_item_status_patch(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Status test", "project_id": pid,
        })
        wfid = r.json()["id"]

        r = await c.patch(f"/api/v1/work-items/{wfid}/status", json={
            "status": "needs_review",
        })
        assert r.status_code == 200
        assert r.json()["status"] == "needs_review"


@pytest.mark.asyncio
async def test_work_item_status_rejects_stale_revision(db_session, app_client, seed_project):
    """A stale status change must not overwrite a newer workflow decision."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/work-items/", json={
            "title": "Concurrent status test", "project_id": pid,
        })
        work_item = created.json()

        advanced = await c.patch(
            f"/api/v1/work-items/{work_item['id']}/status",
            json={"status": "needs_review", "expected_revision": work_item["revision"]},
        )
        assert advanced.status_code == 200
        assert advanced.json()["revision"] == work_item["revision"] + 1

        stale = await c.patch(
            f"/api/v1/work-items/{work_item['id']}/status",
            json={"status": "ready_for_planning", "expected_revision": work_item["revision"]},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"] == "事项已被其他人更新，请刷新后重试"


@pytest.mark.asyncio
async def test_work_item_full_lifecycle(db_session, app_client, seed_project):
    """Test valid status transitions through the full lifecycle."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Lifecycle", "project_id": pid,
        })
        wfid = r.json()["id"]

        for status in ["ready_for_planning", "in_progress", "needs_validation", "done"]:
            r = await c.patch(f"/api/v1/work-items/{wfid}/status", json={"status": status})
            assert r.status_code == 200, f"Failed at transition to {status}"
            assert r.json()["status"] == status


@pytest.mark.asyncio
async def test_work_item_invalid_status_transition(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Bad transition", "project_id": pid,
        })
        wfid = r.json()["id"]
        # Set to done via valid path
        for status in ["ready_for_planning", "in_progress", "needs_validation", "done"]:
            await c.patch(f"/api/v1/work-items/{wfid}/status", json={"status": status})

        # Now try invalid: done -> in_progress
        r = await c.patch(f"/api/v1/work-items/{wfid}/status", json={
            "status": "in_progress",
        })
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_work_item_import(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/import", json={
            "items": [
                {"raw_text": "Item 1"},
                {"raw_text": "Item 2"},
                {"raw_text": ""},
            ],
            "source_type": "pasted_text",
            "project_id": pid,
        })
        assert r.status_code == 200
        body = r.json()
        assert len(body["created"]) == 2
        assert len(body["failed"]) == 1


@pytest.mark.asyncio
async def test_work_item_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.get(f"/api/v1/work-items/{fake_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_work_item_filtering(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Filter test", "project_id": pid, "type": "bug",
        })
        assert r.status_code == 201

        r = await c.get(f"/api/v1/work-items/?project_id={pid}&type=bug")
        assert r.status_code == 200
        assert all(wi["type"] == "bug" for wi in r.json())


@pytest.mark.asyncio
async def test_bulk_status_update_is_ordered_and_supports_revisions(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        first = await c.post("/api/v1/work-items/", json={"title": "First", "project_id": pid})
        second = await c.post("/api/v1/work-items/", json={"title": "Second", "project_id": pid})
        first_body = first.json()
        second_body = second.json()

        response = await c.put(
            "/api/v1/work-items/bulk/status",
            json={
                "ids": [second_body["id"], first_body["id"]],
                "status": "needs_review",
                "expected_revisions": {
                    first_body["id"]: first_body["revision"],
                    second_body["id"]: second_body["revision"],
                },
            },
        )

        assert response.status_code == 200
        assert [item["id"] for item in response.json()] == [
            second_body["id"],
            first_body["id"],
        ]
        assert all(item["revision"] == 2 for item in response.json())


@pytest.mark.asyncio
async def test_bulk_status_update_rolls_back_every_item_on_invalid_transition(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        valid = await c.post("/api/v1/work-items/", json={"title": "Valid", "project_id": pid})
        invalid = await c.post(
            "/api/v1/work-items/",
            json={"title": "Done", "project_id": pid, "status": "done"},
        )
        valid_id = valid.json()["id"]
        invalid_id = invalid.json()["id"]

        response = await c.put(
            "/api/v1/work-items/bulk/status",
            json={
                "ids": [valid_id, invalid_id],
                "status": "in_progress",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errors"] == [
            {
                "id": invalid_id,
                "code": "invalid_transition",
                "reason": "不允许从 done 流转到 in_progress",
            }
        ]
        assert (await c.get(f"/api/v1/work-items/{valid_id}")).json()["status"] == "needs_triage"
        assert (await c.get(f"/api/v1/work-items/{invalid_id}")).json()["status"] == "done"


@pytest.mark.asyncio
async def test_bulk_status_update_returns_conflict_without_partial_write(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        first = await c.post("/api/v1/work-items/", json={"title": "First", "project_id": pid})
        second = await c.post("/api/v1/work-items/", json={"title": "Second", "project_id": pid})
        first_id = first.json()["id"]
        second_id = second.json()["id"]

        response = await c.put(
            "/api/v1/work-items/bulk/status",
            json={
                "ids": [first_id, second_id],
                "status": "needs_review",
                "expected_revisions": {first_id: 999, second_id: 1},
            },
        )

        assert response.status_code == 409
        assert response.json()["detail"]["errors"][0]["code"] == "revision_conflict"
        assert (await c.get(f"/api/v1/work-items/{first_id}")).json()["status"] == "needs_triage"
        assert (await c.get(f"/api/v1/work-items/{second_id}")).json()["status"] == "needs_triage"


@pytest.mark.asyncio
async def test_generic_update_delegates_status_to_status_use_case(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/work-items/", json={"title": "Compatibility", "project_id": pid})
        item = created.json()

        updated = await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"status": "needs_review", "expected_revision": item["revision"]},
        )
        assert updated.status_code == 200
        assert updated.json()["status"] == "needs_review"
        assert updated.json()["revision"] == item["revision"] + 1

        stale = await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"status": "ready_for_planning", "expected_revision": item["revision"]},
        )
        assert stale.status_code == 409
