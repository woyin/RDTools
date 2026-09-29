"""JR-M06: the issues API is retired — every endpoint returns a stable 410.

Defects live on work items (``type=bug``) since JR-M05; the mounted stubs
give old clients an explicit "moved" signal instead of a 404.
"""

import httpx
import pytest


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/issues/"),
        ("POST", "/api/v1/issues/"),
        ("GET", "/api/v1/issues/00000000-0000-0000-0000-000000000001"),
        ("PUT", "/api/v1/issues/00000000-0000-0000-0000-000000000001"),
        ("PATCH", "/api/v1/issues/00000000-0000-0000-0000-000000000001/status"),
        ("DELETE", "/api/v1/issues/00000000-0000-0000-0000-000000000001"),
        ("POST", "/api/v1/issues/00000000-0000-0000-0000-000000000001/triage"),
    ],
)
async def test_issues_endpoints_are_gone_with_410(app_client, method, path):
    async with await _client(app_client) as c:
        r = await c.request(method, path)
        assert r.status_code == 410
        detail = r.json()["detail"]
        assert detail["code"] == "issues_retired"
        assert "工作事项" in detail["message"]
        assert "by-key" in detail["message"]


@pytest.mark.asyncio
async def test_issues_stub_does_not_leak_into_openapi_schema(app_client):
    async with await _client(app_client) as c:
        r = await c.get("/openapi.json")
        assert r.status_code == 200
        paths = r.json()["paths"]
        assert not [p for p in paths if p.startswith("/api/v1/issues")]
