"""JR-U01: work item links API (blocks / duplicates / relates_to)."""

import httpx
import pytest


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_link_crud_and_both_directions(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        a = (await c.post("/api/v1/work-items/", json={"title": "A", "project_id": pid})).json()
        b = (await c.post("/api/v1/work-items/", json={"title": "B", "project_id": pid})).json()

        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "blocks", "target_id": b["id"],
        })
        assert r.status_code == 201, r.text
        link = r.json()
        assert link["direction"] == "outgoing"
        assert link["source"]["key"] == a["key"]
        assert link["target"]["key"] == b["key"]
        assert link["link_type"] == "blocks"

        # Both endpoints see the link, with opposite directions.
        la = (await c.get(f"/api/v1/work-items/{a['id']}/links")).json()
        lb = (await c.get(f"/api/v1/work-items/{b['id']}/links")).json()
        assert [entry["id"] for entry in la] == [link["id"]]
        assert [entry["id"] for entry in lb] == [link["id"]]
        assert lb[0]["direction"] == "incoming"

        # Exact duplicate → 409.
        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "blocks", "target_id": b["id"],
        })
        assert r.status_code == 409

        # Self link → 422.
        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "relates_to", "target_id": a["id"],
        })
        assert r.status_code == 422

        # Unknown target → 404.
        r = await c.post(f"/api/v1/work-items/{a['id']}/links", json={
            "link_type": "relates_to",
            "target_id": "00000000-0000-0000-0000-000000000000",
        })
        assert r.status_code == 404

        # Remove the link; second removal → 404.
        r = await c.delete(f"/api/v1/work-items/{a['id']}/links/{link['id']}")
        assert r.status_code == 204
        assert (await c.get(f"/api/v1/work-items/{a['id']}/links")).json() == []
        r = await c.delete(f"/api/v1/work-items/{a['id']}/links/{link['id']}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_link_on_unknown_item_is_404(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/work-items/00000000-0000-0000-0000-000000000000/links"
        )
        assert r.status_code == 404
