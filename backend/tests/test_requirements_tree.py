"""Requirement hierarchy after JR-M08: trees live on work items.

The old /requirements tree builder is gone (requirements merged into work
items, endpoints answer 410). A requirement's parent/child structure is now
the work item hierarchy (parent_id), so these tests cover the merged
equivalent of the former tree tests.
"""

import httpx
import pytest

pytestmark = pytest.mark.asyncio


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_item(c, pid: str, title: str, *, kind: str, type_: str, parent_id=None):
    payload = {
        "project_id": pid,
        "title": title,
        "type": type_,
        "requirement_kind": kind,
    }
    if parent_id is not None:
        payload["parent_id"] = parent_id
    r = await c.post("/api/v1/work-items", json=payload)
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


async def test_requirement_tree_lives_on_work_items(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        parent_id = await _create_item(
            c, pid, "父需求", kind="business", type_="epic"
        )
        child_id = await _create_item(
            c, pid, "子需求", kind="functional", type_="story", parent_id=parent_id
        )

        r = await c.get(f"/api/v1/work-items/{child_id}")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["parent_id"] == parent_id
        assert body["requirement_kind"] == "functional"

        r = await c.get(f"/api/v1/work-items?project_id={pid}")
        assert r.status_code == 200, r.text
        items = r.json()
        parent = next(i for i in items if i["id"] == parent_id)
        assert parent["requirement_kind"] == "business"
