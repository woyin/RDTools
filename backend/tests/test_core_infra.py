"""Tests for core infrastructure: rate limiter middleware, pagination, deps, database."""

import uuid
from types import SimpleNamespace

import pytest
from jose import JWTError

from app.core import database as db_mod
from app.core import deps as deps_mod
from app.core import rate_limit_middleware as rlm
from app.core.pagination import (
    PaginationParams,
    build_pagination_meta,
    get_pagination_params,
    paginate_query,
)
from app.models.work_item import WorkItem


# ------------------------------------------------ rate limit middleware


def test_rate_limiting_disabled_under_pytest(monkeypatch):
    assert rlm._is_rate_limiting_enabled() is False


def test_rate_limiting_enabled_outside_tests(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("RDTOOLS_DISABLE_RATE_LIMITING", raising=False)
    assert rlm._is_rate_limiting_enabled() is True


@pytest.mark.parametrize("flag", ["1", "true", "yes"])
def test_rate_limiting_disabled_by_env_flag(monkeypatch, flag):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("RDTOOLS_DISABLE_RATE_LIMITING", flag)
    assert rlm._is_rate_limiting_enabled() is False


def _fake_request(path: str):
    return SimpleNamespace(url=SimpleNamespace(path=path))


@pytest.mark.asyncio
async def test_middleware_passthrough_when_disabled():
    mw = rlm.RateLimitMiddleware(app=SimpleNamespace())
    called = []

    async def call_next(request):
        called.append(request)
        return "response"

    result = await mw.dispatch(_fake_request("/api/v1/auth/login"), call_next)
    assert result == "response"
    assert len(called) == 1


@pytest.mark.asyncio
async def test_middleware_profiles_and_skips(monkeypatch):
    monkeypatch.setattr(rlm, "_is_rate_limiting_enabled", lambda: True)
    checks = []
    monkeypatch.setattr(
        rlm, "rate_limiter",
        SimpleNamespace(check=lambda request, **kw: checks.append(kw["endpoint"])),
    )
    mw = rlm.RateLimitMiddleware(app=SimpleNamespace())

    async def call_next(request):
        return "ok"

    # non-API path: no limit check
    assert await mw.dispatch(_fake_request("/docs"), call_next) == "ok"
    # health endpoints: no limit check
    assert await mw.dispatch(_fake_request("/health"), call_next) == "ok"
    # matched profiles
    await mw.dispatch(_fake_request("/api/v1/auth/login"), call_next)
    await mw.dispatch(_fake_request("/api/v1/auth/register"), call_next)
    await mw.dispatch(_fake_request("/api/v1/auth/password"), call_next)
    await mw.dispatch(_fake_request("/api/v1/ai/chat"), call_next)
    await mw.dispatch(_fake_request("/api/v1/search"), call_next)
    await mw.dispatch(_fake_request("/api/v1/integrations/webhooks/x"), call_next)
    # unmatched API path falls back to the default profile
    await mw.dispatch(_fake_request("/api/v1/projects"), call_next)

    assert checks == [
        "auth_login", "auth_register", "auth_password_change",
        "ai_requests", "search", "webhook", "api_default",
    ]


# ------------------------------------------------ pagination


def test_pagination_params_properties():
    params = PaginationParams(page=3, page_size=25)
    assert params.offset == 50
    assert params.limit == 25


def test_get_pagination_params_dependency():
    params = get_pagination_params(page=2, page_size=10, sort_by="title", sort_order="asc")
    assert params.page == 2
    assert params.sort_by == "title"
    assert params.sort_order == "asc"


def test_build_pagination_meta_edges():
    meta = build_pagination_meta(PaginationParams(page=1, page_size=10), total_items=0)
    assert meta.total_pages == 1
    assert meta.has_next is False
    assert meta.next_page is None

    params = PaginationParams(page=2, page_size=10)
    meta = build_pagination_meta(params, total_items=25)
    assert meta.total_pages == 3
    assert meta.has_next is True and meta.next_page == 3
    assert meta.has_prev is True and meta.prev_page == 1


@pytest.mark.asyncio
async def test_paginate_query(db_session, seed_project):
    for i in range(3):
        db_session.add(
            WorkItem(
                id=uuid.uuid4(), project_id=seed_project.id,
                title=f"Page item {i}", type="task", status="open",
            )
        )
    await db_session.flush()

    from sqlalchemy import select

    query = select(WorkItem).where(WorkItem.project_id == seed_project.id)
    items, meta = await paginate_query(db_session, query, PaginationParams(page=1, page_size=2))
    assert len(items) == 2
    assert meta.total_items == 3
    assert meta.has_next is True


# ------------------------------------------------ deps.get_current_user


def _request(path="/api/v1/projects", token=None):
    query_params = {"token": token} if token else {}
    return SimpleNamespace(query_params=query_params, url=SimpleNamespace(path=path))


async def _call_current_user(*args, **kwargs):
    """Drive get_current_user as a yield dependency and return the yielded user."""
    gen = deps_mod.get_current_user(*args, **kwargs)
    try:
        return await gen.__anext__()
    finally:
        await gen.aclose()


@pytest.mark.asyncio
async def test_get_current_user_missing_token(db_session):
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(), credentials=None, db=db_session)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_invalid_jwt(db_session, monkeypatch):
    def boom(token):
        raise JWTError("bad")

    monkeypatch.setattr(deps_mod, "verify_token", boom)
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(token="t"), credentials=None, db=db_session)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_missing_sub(db_session, monkeypatch):
    monkeypatch.setattr(deps_mod, "verify_token", lambda t: SimpleNamespace(sub=None, ver=0))
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(token="t"), credentials=None, db=db_session)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_non_uuid_sub(db_session, monkeypatch):
    monkeypatch.setattr(deps_mod, "verify_token", lambda t: SimpleNamespace(sub="nope", ver=0))
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(token="t"), credentials=None, db=db_session)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_unknown_user(db_session, monkeypatch):
    missing = uuid.uuid4()
    monkeypatch.setattr(deps_mod, "verify_token", lambda t: SimpleNamespace(sub=str(missing), ver=0))
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(token="t"), credentials=None, db=db_session)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_epoch_mismatch(db_session, seed_user, monkeypatch):
    monkeypatch.setattr(
        deps_mod, "verify_token",
        lambda t: SimpleNamespace(sub=str(seed_user.id), ver=seed_user.auth_epoch + 1),
    )
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(token="t"), credentials=None, db=db_session)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_disabled(db_session, seed_user, monkeypatch):
    seed_user.is_active = False
    await db_session.flush()
    monkeypatch.setattr(
        deps_mod, "verify_token",
        lambda t: SimpleNamespace(sub=str(seed_user.id), ver=seed_user.auth_epoch),
    )
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(token="t"), credentials=None, db=db_session)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_get_current_user_must_change_password(db_session, seed_user, monkeypatch):
    seed_user.must_change_password = True
    await db_session.flush()
    monkeypatch.setattr(
        deps_mod, "verify_token",
        lambda t: SimpleNamespace(sub=str(seed_user.id), ver=seed_user.auth_epoch),
    )
    with pytest.raises(Exception) as exc:
        await _call_current_user(_request(token="t"), credentials=None, db=db_session)
    assert exc.value.status_code == 403

    # allowed paths bypass the forced password change
    user = await _call_current_user(
        _request(path="/api/v1/auth/me", token="t"), credentials=None, db=db_session
    )
    assert user.id == seed_user.id


@pytest.mark.asyncio
async def test_get_current_user_success(db_session, seed_user, monkeypatch):
    monkeypatch.setattr(
        deps_mod, "verify_token",
        lambda t: SimpleNamespace(sub=str(seed_user.id), ver=seed_user.auth_epoch),
    )
    creds = SimpleNamespace(credentials="bearer-token")
    user = await _call_current_user(_request(token="t"), credentials=creds, db=db_session)
    assert user.id == seed_user.id


@pytest.mark.asyncio
async def test_get_current_user_publishes_execution_context(db_session, seed_user, monkeypatch):
    from app.core.execution_context import get_execution_context

    monkeypatch.setattr(
        deps_mod, "verify_token",
        lambda t: SimpleNamespace(sub=str(seed_user.id), ver=seed_user.auth_epoch),
    )
    creds = SimpleNamespace(credentials="bearer-token")
    gen = deps_mod.get_current_user(
        _request(token="t"), credentials=creds, db=db_session
    )
    await gen.__anext__()
    context = get_execution_context()
    assert context is not None
    assert context.user_id == seed_user.id
    assert context.entrypoint == "http"
    assert not context.scopes.restricts_projects()
    # Ending the request dependency resets the context for later work.
    await gen.aclose()
    assert get_execution_context() is None


# ------------------------------------------------ database helpers


@pytest.mark.asyncio
async def test_get_db_commits_and_rolls_back():
    gen = db_mod.get_db()
    session = await gen.__anext__()
    assert session is not None
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()  # exhausting the generator runs the commit

    gen = db_mod.get_db()
    await gen.__anext__()
    with pytest.raises(RuntimeError, match="boom"):
        await gen.athrow(RuntimeError("boom"))  # error path rolls back


@pytest.mark.asyncio
async def test_init_db_sqlite_and_non_sqlite(monkeypatch):
    await db_mod.init_db()  # sqlite: create_all is idempotent
    monkeypatch.setattr(db_mod, "_is_sqlite", False)
    await db_mod.init_db()  # non-sqlite: no-op
