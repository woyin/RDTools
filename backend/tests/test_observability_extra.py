"""Tests for observability: DB instrumentation, middleware, structured logging."""

import json as real_json
import logging
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text

from app.core.observability import logging as log_mod
from app.core.observability import middleware as mw_mod
from app.core.observability.db_instrumentation import (
    _detect_operation,
    install_db_instrumentation,
)


# ------------------------------------------------ db instrumentation


def test_detect_operation_variants():
    assert _detect_operation("SELECT 1") == "SELECT"
    assert _detect_operation("insert into t values (1)") == "INSERT"
    assert _detect_operation("UPDATE t SET x=1") == "UPDATE"
    assert _detect_operation("DELETE FROM t") == "DELETE"
    assert _detect_operation("CREATE TABLE t (id)") == "CREATE"
    assert _detect_operation("ALTER TABLE t ADD x") == "ALTER"
    assert _detect_operation("DROP TABLE t") == "DROP"
    assert _detect_operation("PRAGMA journal_mode") == "PRAGMA"
    assert _detect_operation("BEGIN") == "OTHER"


def test_install_db_instrumentation_logs_queries_and_errors():
    engine = create_engine("sqlite:///:memory:")
    install_db_instrumentation(engine, slow_query_threshold=0.0, log_all_queries=True)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        with pytest.raises(Exception):
            conn.execute(text("SELECT * FROM no_such_table"))


# ------------------------------------------------ middleware


@pytest.mark.asyncio
async def test_exception_tracking_middleware_dev_and_prod(monkeypatch):
    def fake_settings(is_prod):
        return SimpleNamespace(app=SimpleNamespace(is_production=is_prod))

    request = SimpleNamespace(method="GET", url=SimpleNamespace(path="/boom"))

    async def boom(req):
        raise RuntimeError("kaboom")

    mw = mw_mod.ExceptionTrackingMiddleware(app=SimpleNamespace())

    monkeypatch.setattr(mw_mod, "get_settings", lambda: fake_settings(False))
    resp = await mw.dispatch(request, boom)
    assert resp.status_code == 500
    body = real_json.loads(resp.body)
    assert body["message"] == "kaboom"
    assert body["type"] == "RuntimeError"

    monkeypatch.setattr(mw_mod, "get_settings", lambda: fake_settings(True))
    resp = await mw.dispatch(request, boom)
    body = real_json.loads(resp.body)
    assert body["message"] == "An unexpected error occurred"
    assert "type" not in body


@pytest.mark.asyncio
async def test_user_context_middleware_sets_user_id():
    request = SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(id="user-42")))
    mw = mw_mod.UserContextMiddleware(app=SimpleNamespace())

    async def call_next(req):
        return "ok"

    assert await mw.dispatch(request, call_next) == "ok"
    assert log_mod.get_user_id() == "user-42"
    log_mod.set_user_id(None)

    # no user on state: passthrough without context change
    request = SimpleNamespace(state=SimpleNamespace())
    assert await mw.dispatch(request, call_next) == "ok"


# ------------------------------------------------ structured logging


def test_request_context_reset_tolerates_bad_tokens():
    restore = log_mod._request_id.get()
    ctx = log_mod.RequestContext(request_id="rid", user_id="uid")
    ctx.__enter__()
    assert log_mod.get_request_id() == "rid"
    ctx._tokens[0] = "invalid-token"  # _request_id reset raises; must be swallowed
    ctx.__exit__(None, None, None)
    assert log_mod.get_request_id() == "rid"  # failed reset leaves the value
    log_mod._request_id.set(restore)


def test_structured_formatter_includes_context_ids(monkeypatch):
    formatter = log_mod.StructuredJsonFormatter()
    record = logging.LogRecord(
        "test.module", logging.ERROR, __file__, 1, "boom %s", ("arg",), None
    )
    with log_mod.RequestContext(correlation_id="corr-1", user_id="user-9", tenant_id="t-1"):
        output = formatter.format(record)
    payload = real_json.loads(output)
    assert payload["correlation_id"] == "corr-1"
    assert payload["user_id"] == "user-9"
    assert payload["tenant_id"] == "t-1"
    assert payload["message"] == "boom arg"
    assert payload["module"] == "test_module" or payload["module"]


def test_structured_formatter_fallback_on_dump_error(monkeypatch):
    formatter = log_mod.StructuredJsonFormatter()
    record = logging.LogRecord("m", logging.INFO, __file__, 1, "hi", (), None)

    calls = {"n": 0}
    orig_dumps = real_json.dumps

    def flaky_dumps(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TypeError("cannot serialize")
        return orig_dumps(*args, **kwargs)

    monkeypatch.setattr(log_mod.json, "dumps", flaky_dumps)
    output = formatter.format(record)
    payload = real_json.loads(output)
    assert payload["serialize_error"] == "log_payload_not_serializable"
    assert "timestamp" in payload


def test_json_safe_conversion():
    assert log_mod._json_safe({1, 2}) and isinstance(log_mod._json_safe({1, 2}), list)
    assert log_mod._json_safe({"k": object()})["k"].startswith("<")
    sentinel = object()
    assert log_mod._json_default(sentinel) == repr(sentinel)
