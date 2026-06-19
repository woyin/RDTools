"""Observability infrastructure for RDTools.

This package provides:
- Structured JSON logging with request correlation IDs
- Prometheus-compatible metrics collection
- Request tracing middleware
- Database query instrumentation
- Exception tracking
"""

from app.core.observability.logging import (
    setup_logging,
    get_logger,
    RequestContext,
    get_request_id,
    get_correlation_id,
    get_user_id,
    set_user_id,
)
from app.core.observability.metrics import metrics_collector
from app.core.observability.middleware import (
    RequestIDMiddleware,
    RequestTimingMiddleware,
    ExceptionTrackingMiddleware,
    UserContextMiddleware,
)

__all__ = [
    "setup_logging",
    "get_logger",
    "RequestContext",
    "get_request_id",
    "get_correlation_id",
    "get_user_id",
    "set_user_id",
    "metrics_collector",
    "RequestIDMiddleware",
    "RequestTimingMiddleware",
    "ExceptionTrackingMiddleware",
    "UserContextMiddleware",
]
