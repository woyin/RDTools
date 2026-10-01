"""Project timelines reuse WorkItem and Milestone records as their source."""

import httpx
import pytest


async def _client(app_instance):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance), base_url="http://testserver"
    )


@pytest.mark.asyncio
async def test_timeline_returns_work_items_milestones_and_dependencies(
    app_client, seed_project, seed_user
):
    project_id = str(seed_project.id)
    async with await _client(app_client) as client:
        milestone_response = await client.post(
            f"/api/v1/projects/{project_id}/milestones",
            json={"name": "Beta", "due_date": "2026-11-02T00:00:00"},
        )
        assert milestone_response.status_code == 201, milestone_response.text
        milestone = milestone_response.json()
        blocker_response = await client.post(
            "/api/v1/work-items/",
            json={
                "title": "前置事项",
                "type": "task",
                "project_id": project_id,
                "owner_id": str(seed_user.id),
                "start_date": "2026-10-01",
                "due_date": "2026-10-03",
            },
        )
        dependent_response = await client.post(
            "/api/v1/work-items/",
            json={
                "title": "Beta 事项",
                "type": "task",
                "project_id": project_id,
                "start_date": "2026-10-04",
                "due_date": "2026-10-08",
                "milestone_id": milestone["id"],
            },
        )
        assert blocker_response.status_code == 201, blocker_response.text
        assert dependent_response.status_code == 201, dependent_response.text
        blocker, dependent = blocker_response.json(), dependent_response.json()
        link = await client.post(
            f"/api/v1/work-items/{blocker['id']}/links",
            json={"link_type": "blocks", "target_id": dependent["id"]},
        )
        assert link.status_code == 201, link.text

        response = await client.get(f"/api/v1/projects/{project_id}/timeline")
        assert response.status_code == 200, response.text
        payload = response.json()
        by_id = {item["id"]: item for item in payload["items"]}
        assert by_id[dependent["id"]]["key"] == dependent["key"]
        assert by_id[dependent["id"]]["start_date"] == "2026-10-04"
        assert by_id[dependent["id"]]["due_date"] == "2026-10-08"
        assert by_id[dependent["id"]]["status_category"] == "todo"
        assert by_id[blocker["id"]]["owner_name"] == (seed_user.full_name or seed_user.username)
        assert by_id[dependent["id"]]["milestone"]["id"] == milestone["id"]
        assert payload["dependencies"] == [{
            "id": link.json()["id"],
            "source_id": blocker["id"],
            "target_id": dependent["id"],
            "source_key": blocker["key"],
            "target_key": dependent["key"],
            "source_title": "前置事项",
            "target_title": "Beta 事项",
        }]
        assert payload["milestones"][0]["id"] == milestone["id"]


@pytest.mark.asyncio
async def test_timeline_date_edits_use_work_item_revision_and_milestone_scope(
    app_client, seed_project
):
    project_id = str(seed_project.id)
    async with await _client(app_client) as client:
        other_project_response = await client.post(
            "/api/v1/projects/",
            json={"name": "Other timeline", "key": "OTHER"},
        )
        assert other_project_response.status_code == 201
        other_project_id = other_project_response.json()["id"]
        foreign_milestone = await client.post(
            f"/api/v1/projects/{other_project_id}/milestones", json={"name": "Foreign"}
        )
        assert foreign_milestone.status_code == 201

        created = await client.post(
            "/api/v1/work-items/",
            json={"title": "Dates", "type": "task", "project_id": project_id},
        )
        assert created.status_code == 201, created.text
        item = created.json()

        cross_project = await client.put(
            f"/api/v1/work-items/{item['id']}",
            json={"milestone_id": foreign_milestone.json()["id"], "expected_revision": item["revision"]},
        )
        assert cross_project.status_code == 422

        stale = await client.put(
            f"/api/v1/work-items/{item['id']}",
            json={"start_date": "2026-10-06", "expected_revision": 999},
        )
        assert stale.status_code == 409

        invalid_dates = await client.put(
            f"/api/v1/work-items/{item['id']}",
            json={
                "start_date": "2026-10-10",
                "due_date": "2026-10-09",
                "expected_revision": item["revision"],
            },
        )
        assert invalid_dates.status_code == 422

        updated = await client.put(
            f"/api/v1/work-items/{item['id']}",
            json={
                "start_date": "2026-10-06",
                "due_date": "2026-10-09",
                "expected_revision": item["revision"],
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["start_date"] == "2026-10-06"
        assert updated.json()["due_date"] == "2026-10-09"
