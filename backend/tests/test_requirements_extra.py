"""JR-M08: /requirements is retired — every endpoint answers 410.

Requirements merged into work items (requirement_kind). The endpoints stay
mounted as stable 410 stubs so legacy clients get an explicit "moved" signal
instead of a 404; the data is reachable through the work-items API.
"""

import httpx
import pytest


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _assert_gone(response: httpx.Response) -> None:
    assert response.status_code == 410, response.text
    assert "并入" in response.json()["detail"]


@pytest.mark.asyncio
async def test_list_requirements_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/requirements/?project_id={seed_project.id}")
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_get_requirement_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/requirements/{seed_project.id}")
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_create_requirement_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/requirements/",
            json={"project_id": str(seed_project.id), "title": "需求"},
        )
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_update_requirement_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.put(
            f"/api/v1/requirements/{seed_project.id}", json={"title": "新标题"}
        )
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_delete_requirement_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/requirements/{seed_project.id}")
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_patch_requirement_status_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.patch(
            f"/api/v1/requirements/{seed_project.id}/status",
            json={"status": "approved"},
        )
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_requirement_children_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/requirements/{seed_project.id}/children")
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_requirement_split_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/requirements/{seed_project.id}/split",
            json={"text": "需求文本"},
        )
        await _assert_gone(r)


@pytest.mark.asyncio
async def test_requirement_clarify_answers_410(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/requirements/{seed_project.id}/clarify",
            json={"text": "需求文本"},
        )
        await _assert_gone(r)
