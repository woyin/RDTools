"""Extra coverage tests for app.filters (search service, saved-filter router)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.filters.schemas import FilterCondition, SavedFilterResponse
from app.filters.service import SearchService
from app.models.project import Project
from app.models.saved_filter import SavedFilter
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _cond(field: str, operator: str, value=None) -> FilterCondition:
    return FilterCondition(field=field, operator=operator, value=value)


@pytest_asyncio.fixture
async def other_user(db_session: AsyncSession) -> User:
    user = User(
        username=f"other-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@other.test",
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def items(db_session: AsyncSession, seed_project: Project):
    a = WorkItem(
        title="Alpha Login Bug",
        project_id=seed_project.id,
        type="bug",
        status="in_progress",
        priority="high",
        completion_percentage=80.0,
        tags=None,
    )
    b = WorkItem(
        title="Beta Task",
        project_id=seed_project.id,
        type="task",
        status="done",
        priority="low",
        completion_percentage=10.0,
        tags="backend",
    )
    c = WorkItem(title="Gamma Unassigned", type="task", status="done", priority="low")
    db_session.add_all([a, b, c])
    await db_session.flush()
    return {"a": a, "b": b, "c": c}


async def _titles(db: AsyncSession, conditions, **kwargs) -> list[str]:
    svc = SearchService(db)
    found = await svc.search(conditions=conditions, **kwargs)
    return [item.title for item in found]


# ---------------------------------------------------------------------------
# SearchService operators
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_operators(db_session, seed_project, items):
    pid = seed_project.id

    # ne
    titles = await _titles(db_session, [_cond("type", "ne", "bug")], project_id=pid)
    assert titles == ["Beta Task"]

    # gt / lt / gte / lte on completion_percentage
    assert await _titles(db_session, [_cond("completion_percentage", "gt", 50)], project_id=pid) == [
        "Alpha Login Bug"
    ]
    assert await _titles(db_session, [_cond("completion_percentage", "lt", 50)], project_id=pid) == [
        "Beta Task"
    ]
    assert await _titles(
        db_session, [_cond("completion_percentage", "gte", 80)], project_id=pid
    ) == ["Alpha Login Bug"]
    assert await _titles(
        db_session, [_cond("completion_percentage", "lte", 10)], project_id=pid
    ) == ["Beta Task"]

    # in with list and with scalar
    titles = await _titles(
        db_session, [_cond("type", "in", ["bug", "task"])], project_id=pid
    )
    assert set(titles) == {"Alpha Login Bug", "Beta Task"}
    assert await _titles(db_session, [_cond("type", "in", "bug")], project_id=pid) == [
        "Alpha Login Bug"
    ]

    # is_empty / is_not_empty
    assert await _titles(db_session, [_cond("tags", "is_empty")], project_id=pid) == [
        "Alpha Login Bug"
    ]
    assert await _titles(db_session, [_cond("tags", "is_not_empty")], project_id=pid) == [
        "Beta Task"
    ]

    # unknown operator passes the statement through unchanged
    titles = await _titles(db_session, [_cond("type", "mystery_op")], project_id=pid)
    assert set(titles) == {"Alpha Login Bug", "Beta Task"}


@pytest.mark.asyncio
async def test_search_without_project_scope_and_sorting(db_session, items):
    # No project filter: includes the item without a project.
    titles = await _titles(db_session, [_cond("type", "eq", "task")])
    assert set(titles) == {"Beta Task", "Gamma Unassigned"}

    # Ascending sort by title.
    svc = SearchService(db_session)
    found = await svc.search(
        conditions=[], sort={"field": "title", "direction": "asc"}
    )
    assert [item.title for item in found][0] == "Alpha Login Bug"

    # Descending sort (explicit direction).
    found = await svc.search(
        conditions=[], sort={"field": "completion_percentage", "direction": "desc"}
    )
    assert found[0].title == "Alpha Login Bug"

    # Default direction is desc; unknown field falls back to the title column.
    found = await svc.search(conditions=[], sort={"field": "not_a_column"})
    assert found[0].title == "Gamma Unassigned"

    # Limit trims results.
    found = await svc.search(conditions=[], limit=1)
    assert len(found) == 1


# ---------------------------------------------------------------------------
# Router: update with conditions/sort serialization
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_filter_serializes_conditions_and_sort(
    db_session, app_client, seed_project
):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/filters/",
            json={
                "name": "Open bugs",
                "project_id": str(seed_project.id),
                "conditions": [{"field": "type", "operator": "eq", "value": "bug"}],
            },
        )
        assert r.status_code == 201
        filter_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/filters/{filter_id}",
            json={
                "conditions": [
                    {"field": "status", "operator": "eq", "value": "done"}
                ],
                "sort": {"field": "title", "direction": "asc"},
                "is_shared": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["is_shared"] is True
        assert body["conditions"] == [{"field": "status", "operator": "eq", "value": "done"}]
        assert body["sort"] == {"field": "title", "direction": "asc"}


@pytest.mark.asyncio
async def test_update_and_delete_foreign_filter_forbidden(
    db_session, app_client, seed_user, other_user
):
    saved = SavedFilter(
        name="Not yours",
        owner_id=other_user.id,
        is_shared=True,
        conditions=json.dumps([{"field": "type", "operator": "eq", "value": "bug"}]),
    )
    db_session.add(saved)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/filters/{saved.id}", json={"name": "hijack"})
        assert r.status_code == 403

        r = await c.delete(f"/api/v1/filters/{saved.id}")
        assert r.status_code == 403

        # Shared filters still show up in the list for other users.
        r = await c.get("/api/v1/filters/")
        assert r.status_code == 200
        assert any(entry["id"] == str(saved.id) for entry in r.json())


@pytest.mark.asyncio
async def test_filter_response_handles_invalid_json_columns(
    db_session, app_client, seed_user
):
    broken = SavedFilter(
        name="Broken JSON",
        owner_id=seed_user.id,
        conditions="this is not json",
        sort="also not json",
    )
    not_a_list = SavedFilter(
        name="Dict conditions",
        owner_id=seed_user.id,
        conditions=json.dumps({"weird": True}),
    )
    db_session.add_all([broken, not_a_list])
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/filters/")
        assert r.status_code == 200
        by_name = {entry["name"]: entry for entry in r.json()}
        assert by_name["Broken JSON"]["conditions"] == []
        assert by_name["Broken JSON"]["sort"] is None
        assert by_name["Dict conditions"]["conditions"] == []


# ---------------------------------------------------------------------------
# Schemas: invalid JSON strings fall through to validation errors
# ---------------------------------------------------------------------------


def test_saved_filter_response_rejects_invalid_json_string():
    with pytest.raises(ValidationError):
        SavedFilterResponse(
            id=uuid.uuid4(),
            name="bad",
            owner_id=uuid.uuid4(),
            conditions="{invalid json",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )


@pytest.mark.asyncio
async def test_save_filter_with_rql_and_favorite(db_session, app_client, seed_project):
    """JR-U06: explicit RQL is validated and stored; favorite is exposed."""
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/filters/",
            json={
                "name": "高优缺陷",
                "project_id": str(seed_project.id),
                "rql": "type = 'bug' AND priority IN ('high', 'critical') ORDER BY updated DESC",
                "is_shared": True,
                "favorite": True,
            },
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["rql"].startswith("type = 'bug'")
        assert body["favorite"] is True
        assert body["conditions"] == []

        # Invalid RQL is rejected with a stable error payload.
        bad = await c.post(
            "/api/v1/filters/",
            json={"name": "坏 RQL", "rql": "status = "},
        )
        assert bad.status_code == 400
        detail = bad.json()["detail"]
        assert "message" in detail and "position" in detail

        # Favorite toggles through the update endpoint.
        r = await c.put(f"/api/v1/filters/{body['id']}", json={"favorite": False})
        assert r.status_code == 200
        assert r.json()["favorite"] is False


@pytest.mark.asyncio
async def test_save_filter_converts_legacy_conditions_to_rql(
    db_session, app_client, seed_project
):
    """JR-U06: legacy conditions are converted to RQL on save."""
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/filters/",
            json={
                "name": "遗留条件",
                "conditions": [{"field": "status", "operator": "eq", "value": "needs_triage"}],
            },
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["rql"] == "status = 'needs_triage'"
        # Legacy conditions are preserved alongside for one version.
        assert body["conditions"] == [
            {"field": "status", "operator": "eq", "value": "needs_triage"}
        ]


@pytest.mark.asyncio
async def test_rql_export_csv_respects_visibility(db_session, app_client, seed_project, items):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/search/work-items/export",
            json={"rql": "status = 'in_progress' ORDER BY created DESC"},
        )
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/csv")
        lines = r.text.strip().splitlines()
        assert lines[0].startswith("key,title,type,status")
        # Exactly the in-progress seeded item is exported.
        assert len(lines) == 2
        assert "Alpha Login Bug" in lines[1]
