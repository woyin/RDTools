"""Extra portfolios router tests: role gate, duplicate key, 404s."""

import uuid

import httpx
import pytest

from app.models.user import UserRole


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_create_portfolio_requires_admin_or_manager(db_session, app_client, seed_user):
    # Default role is developer
    async with _client(app_client) as c:
        r = await c.post("/api/v1/portfolios/", json={"name": "PL", "key": "PLX"})
        assert r.status_code == 403
        assert r.json()["detail"] == "仅管理员或经理可执行此操作"


@pytest.mark.asyncio
async def test_create_portfolio_duplicate_key_conflict(db_session, app_client, seed_user):
    seed_user.role = UserRole.manager.value
    async with _client(app_client) as c:
        r = await c.post("/api/v1/portfolios/", json={"name": "Line A", "key": "LINEA"})
        assert r.status_code == 201, r.text

        r = await c.post("/api/v1/portfolios/", json={"name": "Line A2", "key": "LINEA"})
        assert r.status_code == 409
        assert r.json()["detail"] == "产品线/客户标识已存在"


@pytest.mark.asyncio
async def test_get_portfolio_404(db_session, app_client, seed_user):
    async with _client(app_client) as c:
        r = await c.get(f"/api/v1/portfolios/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "产品线/客户不存在"


@pytest.mark.asyncio
async def test_update_portfolio_404(db_session, app_client, seed_user):
    seed_user.role = UserRole.manager.value
    async with _client(app_client) as c:
        r = await c.put(f"/api/v1/portfolios/{uuid.uuid4()}", json={"name": "X"})
        assert r.status_code == 404
        assert r.json()["detail"] == "产品线/客户不存在"
