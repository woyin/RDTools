"""Extra dashboards router tests: 404 branches for missing dashboards/widgets."""

import uuid

import httpx
import pytest


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_dashboard(c, name: str = "Dash") -> dict:
    r = await c.post("/api/v1/dashboards/", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_update_dashboard_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.put(f"/api/v1/dashboards/{uuid.uuid4()}", json={"name": "x"})
        assert r.status_code == 404
        assert r.json()["detail"] == "仪表盘不存在"


@pytest.mark.asyncio
async def test_delete_dashboard_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/dashboards/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "仪表盘不存在"


@pytest.mark.asyncio
async def test_add_widget_missing_dashboard_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.post(
            f"/api/v1/dashboards/{uuid.uuid4()}/widgets", json={"title": "W"}
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "仪表盘不存在"


@pytest.mark.asyncio
async def test_list_widgets_missing_dashboard_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.get(f"/api/v1/dashboards/{uuid.uuid4()}/widgets")
        assert r.status_code == 404
        assert r.json()["detail"] == "仪表盘不存在"


@pytest.mark.asyncio
async def test_update_widget_missing_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        dash = await _create_dashboard(c)
        r = await c.put(
            f"/api/v1/dashboards/{dash['id']}/widgets/{uuid.uuid4()}",
            json={"title": "W"},
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "组件不存在"


@pytest.mark.asyncio
async def test_delete_widget_missing_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        dash = await _create_dashboard(c)
        r = await c.delete(
            f"/api/v1/dashboards/{dash['id']}/widgets/{uuid.uuid4()}"
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "组件不存在"


@pytest.mark.asyncio
async def test_widget_data_missing_widget_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        dash = await _create_dashboard(c)
        r = await c.get(
            f"/api/v1/dashboards/{dash['id']}/widgets/{uuid.uuid4()}/data"
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "组件不存在"
