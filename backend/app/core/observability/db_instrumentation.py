"""Database query instrumentation for observability.

Hooks into SQLAlchemy's connection event system to:
- Measure query execution time
- Log slow queries with their SQL text and parameters
- Record db_query_duration_seconds and db_slow_queries_total metrics

Usage:
    Call ``install_db_instrumentation(engine)`` once during application
    startup, typically in ``main.py`` or ``database.py``.
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.observability.db")

# Default slow query threshold in seconds
DEFAULT_SLOW_QUERY_THRESHOLD = 1.0


# Weak dict to track start times per connection to avoid polluting connection state
_query_start_times: dict[int, float] = {}


def install_db_instrumentation(
    engine: Engine | AsyncEngine,
    *,
    slow_query_threshold: float = DEFAULT_SLOW_QUERY_THRESHOLD,
    log_all_queries: bool = False,
) -> None:
    """Install SQLAlchemy event listeners for query timing and slow query logging.

    Args:
        engine: The SQLAlchemy engine (sync or async) to instrument.
        slow_query_threshold: Queries slower than this (seconds) are logged
            as warnings and counted in db_slow_queries_total.
        log_all_queries: When True, log every query at DEBUG level.
    """
    sync_engine = engine.sync_engine if isinstance(engine, AsyncEngine) else engine

    @event.listens_for(sync_engine, "before_cursor_execute")
    def _before_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        _query_start_times[id(cursor)] = time.perf_counter()

    @event.listens_for(sync_engine, "after_cursor_execute")
    def _after_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        start = _query_start_times.pop(id(cursor), None)
        if start is None:
            return
        duration = time.perf_counter() - start

        # Determine operation type from SQL statement
        operation = _detect_operation(statement)

        # Record metrics
        metrics_collector.db_query_duration_seconds.observe(
            duration, operation=operation
        )

        # Log all queries at debug level if requested
        if log_all_queries:
            logger.debug(
                "SQL query executed in %.3fs",
                duration,
                extra={
                    "operation": operation,
                    "duration_seconds": duration,
                    "statement_preview": statement[:200],
                },
            )

        # Log slow queries as warnings
        if duration >= slow_query_threshold:
            threshold_str = str(slow_query_threshold)
            metrics_collector.db_slow_queries_total.inc(
                threshold_seconds=threshold_str,
            )
            logger.warning(
                "Slow SQL query detected (%.3fs >= %.3fs threshold)",
                duration,
                slow_query_threshold,
                extra={
                    "operation": operation,
                    "duration_seconds": duration,
                    "threshold_seconds": slow_query_threshold,
                    "statement": statement[:500],
                    "executemany": executemany,
                },
            )

    @event.listens_for(sync_engine, "handle_error")
    def _handle_error(exception_context: Any) -> None:
        logger.error(
            "Database error: %s",
            exception_context.original_exception,
            extra={
                "exception_type": type(exception_context.original_exception).__name__,
                "statement": str(getattr(exception_context, "statement", ""))[:500],
            },
        )


def _detect_operation(statement: str) -> str:
    """Detect the SQL operation type from the statement."""
    upper = statement.strip().upper()
    if upper.startswith("SELECT"):
        return "SELECT"
    elif upper.startswith("INSERT"):
        return "INSERT"
    elif upper.startswith("UPDATE"):
        return "UPDATE"
    elif upper.startswith("DELETE"):
        return "DELETE"
    elif upper.startswith("CREATE"):
        return "CREATE"
    elif upper.startswith("ALTER"):
        return "ALTER"
    elif upper.startswith("DROP"):
        return "DROP"
    elif upper.startswith("PRAGMA"):
        return "PRAGMA"
    return "OTHER"
