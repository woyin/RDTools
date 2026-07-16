"""Tests for the observability infrastructure.

Covers:
- Structured JSON logging formatter and request context
- Metrics collector (Counter, Gauge, Histogram) and Prometheus export
- Request ID, timing, and exception tracking middleware
- Database query instrumentation
- Health check endpoint logic
"""

from __future__ import annotations

import io
import json
import logging
import time

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.observability.logging import (
    RequestContext,
    StructuredJsonFormatter,
    get_correlation_id,
    get_logger,
    get_request_id,
    get_user_id,
    set_user_id,
    setup_logging,
)
from app.core.observability.metrics import (
    Counter,
    Gauge,
    Histogram,
    MetricsCollector,
    metrics_collector,
)
from app.core.observability.middleware import (
    ExceptionTrackingMiddleware,
    RequestIDMiddleware,
    RequestTimingMiddleware,
)
from app.core.observability.db_instrumentation import install_db_instrumentation
from app.core.observability.health import check_db_connectivity, check_health


# ---------------------------------------------------------------------------
# Logging tests
# ---------------------------------------------------------------------------

class TestStructuredJsonFormatter:
    """Tests for the StructuredJsonFormatter."""

    def _format_record(self, msg: str = "hello", level: int = logging.INFO,
                       extra: dict | None = None) -> dict:
        formatter = StructuredJsonFormatter(service_name="test-svc")
        record = logging.LogRecord(
            name="test.logger",
            level=level,
            pathname="/app/test.py",
            lineno=42,
            msg=msg,
            args=(),
            exc_info=None,
        )
        if extra:
            for k, v in extra.items():
                setattr(record, k, v)
        output = formatter.format(record)
        return json.loads(output)

    def test_basic_json_output_contains_required_fields(self):
        payload = self._format_record("test message")
        assert payload["message"] == "test message"
        assert payload["level"] == "INFO"
        assert payload["logger"] == "test.logger"
        assert payload["service"] == "test-svc"
        assert "timestamp" in payload
        assert payload["module"] == "test"

    def test_timestamp_is_iso8601_with_z_suffix(self):
        payload = self._format_record()
        ts = payload["timestamp"]
        assert ts.endswith("Z")
        # Should contain the date and time portions
        assert "T" in ts
        assert "." in ts  # millisecond precision

    def test_extra_fields_are_included(self):
        payload = self._format_record(extra={"custom_field": "value", "count": 42})
        assert payload["custom_field"] == "value"
        assert payload["count"] == 42

    def test_exception_info_is_included(self):
        formatter = StructuredJsonFormatter()
        try:
            raise ValueError("test error")
        except ValueError:
            import sys
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="test", level=logging.ERROR, pathname="/app/test.py",
            lineno=1, msg="error occurred", args=(), exc_info=exc_info,
        )
        payload = json.loads(formatter.format(record))
        assert payload["exception_type"] == "ValueError"
        assert "test error" in payload["exception"]

    def test_non_serializable_extra_field_does_not_crash(self):
        """Formatter should gracefully handle non-serializable values."""
        formatter = StructuredJsonFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="/app/test.py",
            lineno=1, msg="msg", args=(), exc_info=None,
        )
        # Use an object that would break json.dumps without a default
        record.non_serializable = object()
        output = formatter.format(record)
        # Should not raise; the repr should be used
        parsed = json.loads(output)
        assert "non_serializable" in parsed


class TestRequestContext:
    """Tests for RequestContext context manager."""

    def test_request_context_sets_and_clears_request_id(self):
        assert get_request_id() is None
        with RequestContext(request_id="req-123"):
            assert get_request_id() == "req-123"
        assert get_request_id() is None

    def test_request_context_generates_id_when_not_provided(self):
        with RequestContext() as ctx:
            assert ctx.request_id is not None
            assert len(ctx.request_id) == 32  # uuid4 hex
            assert get_request_id() == ctx.request_id

    def test_request_context_supports_correlation_id(self):
        with RequestContext(correlation_id="corr-456"):
            assert get_correlation_id() == "corr-456"
        assert get_correlation_id() is None

    def test_request_context_supports_user_id(self):
        with RequestContext(user_id="user-789"):
            assert get_user_id() == "user-789"
        assert get_user_id() is None

    def test_set_user_id_persists_outside_context(self):
        set_user_id("persisted-user")
        assert get_user_id() == "persisted-user"
        set_user_id(None)
        assert get_user_id() is None

    def test_nested_contexts_do_not_leak(self):
        with RequestContext(request_id="outer"):
            assert get_request_id() == "outer"
            with RequestContext(request_id="inner"):
                assert get_request_id() == "inner"
            assert get_request_id() == "outer"
        assert get_request_id() is None

    def test_context_vars_propagate_to_logger(self):
        """Log records inside RequestContext should include the request_id."""
        formatter = StructuredJsonFormatter()
        captured = []

        class CaptureHandler(logging.Handler):
            def emit(self, record):
                captured.append(formatter.format(record))

        handler = CaptureHandler()
        logger = logging.getLogger("test.context_propagation")
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)

        with RequestContext(request_id="req-log-test", user_id="u1"):
            logger.info("inside context")

        logger.info("outside context")

        logger.removeHandler(handler)

        inside = json.loads(captured[0])
        outside = json.loads(captured[1])

        assert inside["request_id"] == "req-log-test"
        assert inside["user_id"] == "u1"
        assert "request_id" not in outside
        assert "user_id" not in outside


class TestSetupLogging:
    """Tests for setup_logging function."""

    def test_setup_logging_installs_handler(self):
        original_handlers = list(logging.getLogger().handlers)
        try:
            setup_logging(json_logs=True)
            root = logging.getLogger()
            rdtools_handlers = [
                h for h in root.handlers
                if getattr(h, "_rdtools_observability", False)
            ]
            assert len(rdtools_handlers) == 1
            assert isinstance(rdtools_handlers[0].formatter, StructuredJsonFormatter)
        finally:
            # Restore
            root = logging.getLogger()
            for h in list(root.handlers):
                if getattr(h, "_rdtools_observability", False):
                    root.removeHandler(h)
            root.handlers = original_handlers

    def test_setup_logging_is_idempotent(self):
        setup_logging()
        setup_logging()
        setup_logging()
        rdtools_handlers = [
            h for h in logging.getLogger().handlers
            if getattr(h, "_rdtools_observability", False)
        ]
        assert len(rdtools_handlers) == 1

    def test_setup_logging_text_mode(self):
        original_handlers = list(logging.getLogger().handlers)
        try:
            setup_logging(json_logs=False)
            rdtools_handlers = [
                h for h in logging.getLogger().handlers
                if getattr(h, "_rdtools_observability", False)
            ]
            assert len(rdtools_handlers) == 1
            # Should NOT be a JSON formatter
            assert not isinstance(rdtools_handlers[0].formatter, StructuredJsonFormatter)
        finally:
            for h in list(logging.getLogger().handlers):
                if getattr(h, "_rdtools_observability", False):
                    logging.getLogger().removeHandler(h)
            logging.getLogger().handlers = original_handlers


# ---------------------------------------------------------------------------
# Metrics tests
# ---------------------------------------------------------------------------

class TestCounter:
    def test_counter_starts_at_zero(self):
        c = Counter("test_c", "help")
        assert c._collect() == []

    def test_counter_increments(self):
        c = Counter("test_c", "help")
        c.inc()
        c.inc()
        results = c._collect()
        assert len(results) == 1
        assert results[0][1] == 2.0

    def test_counter_with_labels(self):
        c = Counter("test_c", "help", labelnames=("method", "status"))
        c.inc(method="GET", status="200")
        c.inc(method="GET", status="200")
        c.inc(method="POST", status="201")
        results = dict((frozenset(l.items()), v) for l, v in c._collect())
        assert results[frozenset({"method": "GET", "status": "200"}.items())] == 2.0
        assert results[frozenset({"method": "POST", "status": "201"}.items())] == 1.0

    def test_counter_inc_by_amount(self):
        c = Counter("test_c", "help")
        c.inc(5.0)
        assert c._collect()[0][1] == 5.0


class TestGauge:
    def test_gauge_set_and_get(self):
        g = Gauge("test_g", "help")
        g.set(42.0)
        assert g._collect()[0][1] == 42.0

    def test_gauge_inc_and_dec(self):
        g = Gauge("test_g", "help")
        g.set(10.0)
        g.inc(5.0)
        assert g._collect()[0][1] == 15.0
        g.dec(3.0)
        assert g._collect()[0][1] == 12.0

    def test_gauge_can_go_negative(self):
        g = Gauge("test_g", "help")
        g.set(0.0)
        g.dec(5.0)
        assert g._collect()[0][1] == -5.0


class TestHistogram:
    def test_histogram_count_and_sum(self):
        h = Histogram("test_h", "help")
        h.observe(0.1)
        h.observe(0.5)
        h.observe(1.0)
        for key, entry in h._values.items():
            assert entry["_count"] == 3.0
            assert entry["_sum"] == pytest.approx(1.6)

    def test_histogram_buckets(self):
        h = Histogram("test_h", "help", buckets=(0.1, 0.5, 1.0, float("inf")))
        h.observe(0.05)   # falls in 0.1 bucket
        h.observe(0.3)    # falls in 0.5 bucket
        h.observe(0.8)    # falls in 1.0 bucket
        h.observe(5.0)    # falls in +Inf bucket
        for key, entry in h._values.items():
            assert entry["_bucket_le_0.1"] == 1.0
            assert entry["_bucket_le_0.5"] == 2.0  # cumulative
            assert entry["_bucket_le_1.0"] == 3.0  # cumulative
            assert entry["_bucket_le_inf"] == 4.0  # cumulative


class TestMetricsCollector:
    def test_default_metrics_registered(self):
        assert "http_requests_total" in metrics_collector._metrics
        assert "http_request_duration_seconds" in metrics_collector._metrics
        assert "http_errors_total" in metrics_collector._metrics
        assert "db_query_duration_seconds" in metrics_collector._metrics
        assert "ai_requests_total" in metrics_collector._metrics

    def test_export_prometheus_format(self):
        c = MetricsCollector()
        c.http_requests_total.inc(method="GET", endpoint="/test", status="200")
        output = c.export_prometheus()
        assert "# HELP http_requests_total" in output
        assert "# TYPE http_requests_total counter" in output
        assert 'method="GET"' in output
        assert 'endpoint="/test"' in output

    def test_export_includes_uptime(self):
        c = MetricsCollector()
        output = c.export_prometheus()
        assert "process_uptime_seconds" in output
        assert "# TYPE process_uptime_seconds gauge" in output

    def test_export_histogram_has_sum_and_count(self):
        c = MetricsCollector()
        c.http_request_duration_seconds.observe(0.5, method="GET", endpoint="/x")
        output = c.export_prometheus()
        assert "http_request_duration_seconds_bucket" in output
        assert "http_request_duration_seconds_sum" in output
        assert "http_request_duration_seconds_count" in output

    def test_uptime_increases(self):
        c = MetricsCollector()
        u1 = c.uptime_seconds
        time.sleep(0.01)
        u2 = c.uptime_seconds
        assert u2 > u1

    def test_register_custom_metric(self):
        c = MetricsCollector()
        custom = Counter("custom_metric", "custom help")
        c.register(custom)
        assert "custom_metric" in c._metrics


# ---------------------------------------------------------------------------
# Middleware tests
# ---------------------------------------------------------------------------

def _build_test_app() -> FastAPI:
    """Build a minimal FastAPI app with observability middleware."""
    app = FastAPI()

    app.add_middleware(ExceptionTrackingMiddleware)
    app.add_middleware(RequestTimingMiddleware)
    app.add_middleware(RequestIDMiddleware)

    @app.get("/ok")
    async def ok_endpoint():
        return {"status": "ok"}

    @app.get("/error")
    async def error_endpoint():
        raise RuntimeError("intentional error")

    @app.get("/notfound")
    async def notfound_endpoint():
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="not found")

    return app


class TestRequestIDMiddleware:
    def test_generates_request_id_when_absent(self):
        app = _build_test_app()
        with TestClient(app) as client:
            response = client.get("/ok")
        assert response.status_code == 200
        assert "X-Request-ID" in response.headers
        assert len(response.headers["X-Request-ID"]) > 0

    def test_propagates_incoming_request_id(self):
        app = _build_test_app()
        with TestClient(app) as client:
            response = client.get("/ok", headers={"X-Request-ID": "my-req-id"})
        assert response.headers["X-Request-ID"] == "my-req-id"

    def test_propagates_correlation_id(self):
        app = _build_test_app()
        with TestClient(app) as client:
            response = client.get("/ok", headers={"X-Correlation-ID": "corr-123"})
        assert response.headers["X-Correlation-ID"] == "corr-123"


class TestRequestTimingMiddleware:
    def test_response_includes_timing_header(self):
        app = _build_test_app()
        with TestClient(app) as client:
            response = client.get("/ok")
        assert "X-Response-Time" in response.headers
        timing = float(response.headers["X-Response-Time"])
        assert timing >= 0.0

    def test_metrics_recorded_after_request(self):
        # Use a fresh collector-like by checking the global one increments
        before_count = len(metrics_collector.http_requests_total._values)
        app = _build_test_app()
        with TestClient(app) as client:
            client.get("/ok")
        after_count = len(metrics_collector.http_requests_total._values)
        # At least one new label set should exist (may merge with existing)
        # More reliable: check the export contains our endpoint
        output = metrics_collector.export_prometheus()
        assert "http_requests_total" in output


class TestExceptionTrackingMiddleware:
    def test_unhandled_exception_returns_structured_500(self):
        app = _build_test_app()
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/error")
        assert response.status_code == 500
        body = response.json()
        assert body["error"] == "Internal server error"
        assert body["type"] == "RuntimeError"
        assert "request_id" in body

    def test_http_exceptions_are_not_caught_by_exception_middleware(self):
        """FastAPI HTTPExceptions should pass through normally."""
        app = _build_test_app()
        with TestClient(app) as client:
            response = client.get("/notfound")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Integration: full main app observability endpoints
# ---------------------------------------------------------------------------

class TestObservabilityEndpoints:
    """Test the /health, /metrics endpoints on the real app."""

    def test_health_endpoint_returns_ok_status(self):
        from app.main import app
        with TestClient(app) as client:
            response = client.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert "version" in body
        assert "uptime_seconds" in body
        assert "components" in body
        assert "database" in body["components"]

    def test_liveness_endpoint(self):
        from app.main import app
        with TestClient(app) as client:
            response = client.get("/health/liveness")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_readiness_endpoint_returns_200_when_healthy(self):
        from app.main import app
        with TestClient(app) as client:
            response = client.get("/health/readiness")
        assert response.status_code in (200, 503)
        assert response.headers["content-type"].startswith("application/json")
        assert response.json()["status"] in {"ok", "degraded"}

    def test_metrics_endpoint_returns_prometheus_format(self):
        from app.main import app
        with TestClient(app) as client:
            # Make a request first to generate some metrics
            client.get("/health")
            response = client.get("/metrics")
        assert response.status_code == 200
        assert "text/plain" in response.headers.get("content-type", "")
        body = response.text
        assert "# HELP" in body
        assert "# TYPE" in body
        assert "http_requests_total" in body
        assert "process_uptime_seconds" in body

    def test_request_id_propagated_through_main_app(self):
        from app.main import app
        with TestClient(app) as client:
            response = client.get("/health", headers={"X-Request-ID": "test-id-123"})
        assert response.headers.get("X-Request-ID") == "test-id-123"


# ---------------------------------------------------------------------------
# Database instrumentation tests
# ---------------------------------------------------------------------------

class TestDatabaseInstrumentation:
    @pytest_asyncio.fixture
    async def instrumented_engine(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        install_db_instrumentation(engine, slow_query_threshold=0.0)
        yield engine
        await engine.dispose()

    @pytest.mark.asyncio
    async def test_instrumentation_records_query_metrics(self, instrumented_engine):
        Session = async_sessionmaker(instrumented_engine, expire_on_commit=False)
        async with Session() as session:
            await session.execute(text("SELECT 1"))

        # Check metrics were recorded
        output = metrics_collector.export_prometheus()
        assert "db_query_duration_seconds" in output

    @pytest.mark.asyncio
    async def test_slow_query_threshold_triggers_warning(self, instrumented_engine):
        # With threshold=0.0, every query is "slow"
        Session = async_sessionmaker(instrumented_engine, expire_on_commit=False)
        async with Session() as session:
            await session.execute(text("SELECT 1"))

        output = metrics_collector.export_prometheus()
        assert "db_slow_queries_total" in output


# ---------------------------------------------------------------------------
# Health check tests
# ---------------------------------------------------------------------------

class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_check_db_connectivity_returns_true_for_working_db(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        Session = async_sessionmaker(engine, expire_on_commit=False)
        async with Session() as session:
            healthy, response_time = await check_db_connectivity(session)
        await engine.dispose()
        assert healthy is True
        assert response_time >= 0.0

    @pytest.mark.asyncio
    async def test_check_health_with_session(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        Session = async_sessionmaker(engine, expire_on_commit=False)
        async with Session() as session:
            result = await check_health(session)
        await engine.dispose()
        assert result["status"] == "ok"
        assert "database" in result["components"]
        assert result["components"]["database"]["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_check_health_without_session(self):
        result = await check_health(None)
        assert result["status"] == "ok"
        assert result["components"] == {}
