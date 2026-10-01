"""JR-W02 regressions for project-scoped status lifecycle configuration."""

from __future__ import annotations

import httpx
import pytest
import pytest_asyncio


@pytest_asyncio.fixture
async def client(app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as value:
        yield value


async def _create_status(client, project_id, **overrides):
    payload = {
        "project_id": str(project_id),
        "key": "awaiting_qa",
        "name": "等待 QA",
        "category": "in_progress",
    }
    payload.update(overrides)
    response = await client.post("/api/v1/workflows/statuses", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_project_status_catalog_has_protected_system_states(
    client, seed_project, db_session
):
    # Persist the same built-in rows that project creation and the Alembic
    # migration install in production; the shared test fixture seeds a bare
    # Project for speed.
    from app.workflows.statuses import ensure_project_statuses

    await ensure_project_statuses(db_session, seed_project.id)
    response = await client.get(
        "/api/v1/workflows/statuses", params={"project_id": str(seed_project.id)}
    )
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 7
    assert all(row["is_system"] and row["is_active"] for row in rows)

    done = next(row for row in rows if row["key"] == "done")
    response = await client.put(
        f"/api/v1/workflows/statuses/{done['id']}", json={"is_active": False}
    )
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_custom_done_status_requires_rule_and_sets_resolution(client, seed_project):
    status = await _create_status(
        client,
        seed_project.id,
        key="verified",
        name="已验证",
        category="done",
    )
    item_response = await client.post(
        "/api/v1/work-items/",
        json={"title": "使用自定义完成态", "type": "task", "project_id": str(seed_project.id)},
    )
    assert item_response.status_code == 201, item_response.text
    item = item_response.json()

    response = await client.patch(
        f"/api/v1/work-items/{item['id']}/status", json={"status": status["key"]}
    )
    assert response.status_code == 422

    response = await client.post(
        "/api/v1/workflows/",
        json={
            "project_id": str(seed_project.id),
            "entity_type": "work_item",
            "name": "验证通过",
            "from_status": "needs_triage",
            "to_status": status["key"],
        },
    )
    assert response.status_code == 201, response.text

    response = await client.patch(
        f"/api/v1/work-items/{item['id']}/status", json={"status": status["key"]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "verified"
    assert response.json()["resolution"] == "done"

    response = await client.put(
        f"/api/v1/workflows/statuses/{status['id']}", json={"is_active": False}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["work_item_count"] == 1


@pytest.mark.asyncio
async def test_bulk_transition_into_custom_done_sets_resolution(client, seed_project):
    status = await _create_status(
        client,
        seed_project.id,
        key="accepted_done",
        name="验收完成",
        category="done",
    )
    items = []
    for index in range(2):
        response = await client.post(
            "/api/v1/work-items/",
            json={
                "title": f"批量完成 {index}",
                "type": "task",
                "project_id": str(seed_project.id),
            },
        )
        assert response.status_code == 201, response.text
        items.append(response.json())
    rule = await client.post(
        "/api/v1/workflows/",
        json={
            "project_id": str(seed_project.id),
            "entity_type": "work_item",
            "name": "批量验收",
            "from_status": "needs_triage",
            "to_status": status["key"],
        },
    )
    assert rule.status_code == 201, rule.text

    response = await client.put(
        "/api/v1/work-items/bulk/status",
        json={"ids": [item["id"] for item in items], "status": status["key"]},
    )
    assert response.status_code == 200, response.text
    assert {item["status"] for item in response.json()} == {status["key"]}
    assert {item["resolution"] for item in response.json()} == {"done"}


@pytest.mark.asyncio
async def test_inactive_status_is_rejected_for_new_items(client, seed_project):
    status = await _create_status(client, seed_project.id)
    response = await client.put(
        f"/api/v1/workflows/statuses/{status['id']}", json={"is_active": False}
    )
    assert response.status_code == 200, response.text

    response = await client.post(
        "/api/v1/work-items/",
        json={
            "title": "不能使用停用状态",
            "type": "task",
            "project_id": str(seed_project.id),
            "status": status["key"],
        },
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_work_item_rules_reject_unknown_or_inactive_status_keys(client, seed_project):
    response = await client.post(
        "/api/v1/workflows/",
        json={
            "project_id": str(seed_project.id),
            "entity_type": "work_item",
            "name": "不存在的状态",
            "from_status": "needs_triage",
            "to_status": "missing_status",
        },
    )
    assert response.status_code == 422

    status = await _create_status(client, seed_project.id)
    await client.put(f"/api/v1/workflows/statuses/{status['id']}", json={"is_active": False})
    response = await client.post(
        "/api/v1/workflows/",
        json={
            "project_id": str(seed_project.id),
            "entity_type": "work_item",
            "name": "停用状态规则",
            "from_status": "needs_triage",
            "to_status": status["key"],
        },
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_unmapped_status_is_reported_by_project_board_and_can_be_mapped(
    client, seed_project
):
    status = await _create_status(client, seed_project.id)
    item_response = await client.post(
        "/api/v1/work-items/",
        json={
            "title": "看板上不能丢失",
            "type": "task",
            "project_id": str(seed_project.id),
            "status": status["key"],
        },
    )
    assert item_response.status_code == 201, item_response.text

    response = await client.get(
        "/api/v1/work-items/board", params={"project": seed_project.key}
    )
    assert response.status_code == 200, response.text
    board_data = response.json()
    assert status["key"] in {row["key"] for row in board_data["unmapped_statuses"]}
    assert item_response.json()["id"] in {row["id"] for row in board_data["items"]}

    create_board = await client.post(
        "/api/v1/kanban/boards",
        json={"project_id": str(seed_project.id), "name": "状态映射验证"},
    )
    assert create_board.status_code == 201, create_board.text
    board_id = create_board.json()["id"]
    board_response = await client.get(f"/api/v1/kanban/boards/{board_id}")
    column = next(
        item for item in board_response.json()["columns"] if item["status_key"] == "in_progress"
    )
    response = await client.put(
        f"/api/v1/kanban/boards/{board_id}/columns/{column['id']}",
        json={"statuses": ["in_progress", status["key"]]},
    )
    assert response.status_code == 200, response.text

    response = await client.get(
        "/api/v1/work-items/board", params={"project": seed_project.key}
    )
    assert response.status_code == 200, response.text
    assert status["key"] not in {
        row["key"] for row in response.json()["unmapped_statuses"]
    }


@pytest.mark.asyncio
async def test_custom_done_items_remain_visible_on_project_board(client, seed_project):
    status = await _create_status(
        client,
        seed_project.id,
        key="verified_done",
        name="已验收完成",
        category="done",
    )
    item = await client.post(
        "/api/v1/work-items/",
        json={
            "title": "自定义完成态仍可见",
            "type": "task",
            "project_id": str(seed_project.id),
            "status": status["key"],
        },
    )
    assert item.status_code == 201, item.text

    response = await client.get(
        "/api/v1/work-items/board", params={"project": seed_project.key}
    )
    assert response.status_code == 200, response.text
    assert item.json()["id"] in {row["id"] for row in response.json()["items"]}
    assert status["key"] in {
        row["key"] for row in response.json()["unmapped_statuses"]
    }
