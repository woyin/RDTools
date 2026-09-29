"""JR-B01: GET /api/v1/features module visibility switches."""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio

ENABLEABLE_MODULES = (
    "insights",
    "repos",
    "traceability",
    "gantt",
    "lean_kanban",
    "ai_agent",
    "ai_sdlc",
    "five_whys",
    "value_map",
    "pm_assessment",
    "processes",
    "defect_analysis",
    "custom_dashboard",
    "metrics",
)


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_features_default_hides_every_optional_module(client):
    """默认只显示核心模块：所有可开关模块均返回 False。"""
    response = await client.get("/api/v1/features")
    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == set(ENABLEABLE_MODULES)
    assert all(value is False for value in body.values())


async def test_features_values_are_booleans_only(client):
    response = await client.get("/api/v1/features")
    body = response.json()
    assert all(isinstance(value, bool) for value in body.values())


async def test_admin_config_reenables_a_module(client, monkeypatch):
    """RDTOOLS_FEATURES__*（对应 settings.features 字段）打开后端点返回 True。"""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings().features, "insights", True)
    response = await client.get("/api/v1/features")
    assert response.status_code == 200
    body = response.json()
    assert body["insights"] is True
    assert body["repos"] is False


async def test_features_requires_authentication():
    """未认证访问被拒绝（端点挂在 get_current_user 之后）。"""
    from app.main import app

    assert not app.dependency_overrides
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/features")
    assert response.status_code == 401
