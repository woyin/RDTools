"""Tests for core misc modules: GUID type, outbound URL guard, entity scope, CRUD, health."""

import socket
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql, sqlite

from app.core import outbound_http
from app.core.base_crud import crud_service, not_found_error
from app.core.entity_scope import resolve_entity_project_id
from app.core.observability.health import check_db_connectivity, check_health
from app.core.security import pwd_context
from app.core.types import GUID
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem


# ------------------------------------------------ GUID type


def test_guid_postgres_branch():
    pg = postgresql.dialect()
    guid = GUID()
    guid.load_dialect_impl(pg)

    value = uuid.uuid4()
    assert guid.process_bind_param(value, pg) == value
    assert guid.process_bind_param(str(value), pg) == value
    assert guid.process_result_value(value, pg) == value


def test_guid_sqlite_branch():
    sq = sqlite.dialect()
    guid = GUID()
    guid.load_dialect_impl(sq)

    value = uuid.uuid4()
    assert guid.process_bind_param(value, sq) == value.hex
    assert guid.process_bind_param(value.hex, sq) == value.hex
    assert guid.process_bind_param(None, sq) is None
    assert guid.process_result_value(value.hex, sq) == value
    assert guid.process_result_value(None, sq) is None


# ------------------------------------------------ outbound URL validation


@pytest.mark.asyncio
async def test_outbound_url_scheme_and_credentials():
    for bad in ("ftp://example.com", "https://user:pw@example.com", "not-a-url"):
        with pytest.raises(ValueError):
            await outbound_http.validate_outbound_url(bad)


@pytest.mark.asyncio
async def test_outbound_url_blocks_localhost():
    with pytest.raises(ValueError):
        await outbound_http.validate_outbound_url("https://localhost/x")
    with pytest.raises(ValueError):
        await outbound_http.validate_outbound_url("https://foo.localhost/x")


@pytest.mark.asyncio
async def test_outbound_url_dns_failure(monkeypatch):
    def fake_getaddrinfo(*args, **kwargs):
        raise socket.gaierror("no dns")

    monkeypatch.setattr(outbound_http.socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ValueError, match="无法解析"):
        await outbound_http.validate_outbound_url("https://example.com/x")


@pytest.mark.asyncio
async def test_outbound_url_empty_and_private_results(monkeypatch):
    monkeypatch.setattr(outbound_http.socket, "getaddrinfo", lambda *a, **k: [])
    with pytest.raises(ValueError, match="无法解析"):
        await outbound_http.validate_outbound_url("https://example.com/x")

    private = [(2, 1, 6, "", ("127.0.0.1", 443))]
    monkeypatch.setattr(outbound_http.socket, "getaddrinfo", lambda *a, **k: private)
    with pytest.raises(ValueError, match="私有网络"):
        await outbound_http.validate_outbound_url("https://example.com/x")


@pytest.mark.asyncio
async def test_outbound_url_allows_global(monkeypatch):
    public = [(2, 1, 6, "", ("93.184.216.34", 443))]
    monkeypatch.setattr(outbound_http.socket, "getaddrinfo", lambda *a, **k: public)
    await outbound_http.validate_outbound_url("https://example.com/x")


# ------------------------------------------------ entity scope


@pytest.mark.asyncio
async def test_resolve_entity_project_and_work_item(db_session, seed_project):
    assert (
        await resolve_entity_project_id(db_session, "project", seed_project.id)
        == seed_project.id
    )

    item = WorkItem(
        id=uuid.uuid4(), project_id=seed_project.id,
        title="Scope probe", type="task", status="open",
    )
    db_session.add(item)
    await db_session.flush()
    assert (
        await resolve_entity_project_id(db_session, "work_item", item.id)
        == seed_project.id
    )


@pytest.mark.asyncio
async def test_resolve_entity_wiki_page(db_session, seed_user, seed_project):
    space = WikiSpace(id=uuid.uuid4(), project_id=seed_project.id, name="Scope Space")
    db_session.add(space)
    await db_session.flush()
    page = WikiPage(
        id=uuid.uuid4(), space_id=space.id, title="Scope Page", author_id=seed_user.id
    )
    db_session.add(page)
    await db_session.flush()
    assert (
        await resolve_entity_project_id(db_session, "wiki_page", page.id)
        == seed_project.id
    )


@pytest.mark.asyncio
async def test_resolve_entity_errors(db_session):
    with pytest.raises(HTTPException) as exc:
        await resolve_entity_project_id(db_session, "spaceship", uuid.uuid4())
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc:
        await resolve_entity_project_id(db_session, "work_item", uuid.uuid4())
    assert exc.value.status_code == 404


# ------------------------------------------------ base_crud helpers


@pytest.mark.asyncio
async def test_crud_list_order_by_and_factory(db_session, seed_project):
    for title in ("b-second", "a-first"):
        db_session.add(
            WorkItem(
                id=uuid.uuid4(), project_id=seed_project.id,
                title=title, type="task", status="open",
            )
        )
    await db_session.flush()

    service = crud_service(WorkItem, db_session)
    items, total = await service.list(project_id=seed_project.id, order_by="title", order_desc=False)
    assert total == 2
    assert [i.title for i in items] == ["a-first", "b-second"]

    items, _ = await service.list(project_id=seed_project.id, order_by="title", order_desc=True)
    assert items[0].title == "b-second"

    # unknown order field falls back to created_at ordering
    items, _ = await service.list(project_id=seed_project.id, order_by="no_such_column")
    assert len(items) == 2


def test_not_found_error_message():
    err = not_found_error("Issue")
    assert err.status_code == 404
    assert "Issue" in err.detail


# ------------------------------------------------ health


@pytest.mark.asyncio
async def test_check_db_connectivity_failure():
    class BrokenSession:
        async def execute(self, *args):
            raise RuntimeError("db down")

    healthy, elapsed = await check_db_connectivity(BrokenSession())
    assert healthy is False
    assert elapsed >= 0


@pytest.mark.asyncio
async def test_check_health_degraded_when_db_down():
    class BrokenSession:
        async def execute(self, *args):
            raise RuntimeError("db down")

    report = await check_health(BrokenSession())
    assert report["status"] == "degraded"
    assert report["components"]["database"]["status"] == "unhealthy"

    report = await check_health(None)
    assert report["status"] == "ok"
    assert report["components"] == {}


# ------------------------------------------------ security fallback


def test_password_verify_rejects_malformed_hash():
    assert pwd_context.verify("anything", "not-a-real-hash") is False
