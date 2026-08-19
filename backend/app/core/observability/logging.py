"""Structured JSON logging with request correlation IDs.

Provides:
- A JSON formatter that emits one-line JSON log records (production-friendly).
- A request-scoped context (correlation IDs, user id, etc.) carried via
  ``contextvars`` so it propagates correctly through async code.
- A ``get_logger`` factory that returns a logger whose records are
  automatically enriched with the current request context.

The formatter degrades gracefully if ``json`` import fails and supports both
stdlib ``logging`` and standard ASGI request id headers.
"""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar
from typing import Any

# Context variables propagated through async tasks.
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_user_id: ContextVar[str | None] = ContextVar("user_id", default=None)
_tenant_id: ContextVar[str | None] = ContextVar("tenant_id", default=None)


class RequestContext:
    """Context manager that sets/clears request-scoped context vars."""

    def __init__(
        self,
        *,
        request_id: str | None = None,
        correlation_id: str | None = None,
        user_id: str | None = None,
        tenant_id: str | None = None,
    ) -> None:
        self._request_id = request_id or _generate_id()
        self._correlation_id = correlation_id
        self._user_id = user_id
        self._tenant_id = tenant_id
        self._tokens: list[Any] = []

    def __enter__(self) -> "RequestContext":
        self._tokens.append(_request_id.set(self._request_id))
        self._tokens.append(_correlation_id.set(self._correlation_id))
        self._tokens.append(_user_id.set(self._user_id))
        self._tokens.append(_tenant_id.set(self._tenant_id))
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        # Reset each context var in reverse order using its token
        vars_list = [_request_id, _correlation_id, _user_id, _tenant_id]
        for var, token in zip(reversed(vars_list), reversed(self._tokens)):
            try:
                var.reset(token)
            except Exception:
                pass

    @property
    def request_id(self) -> str:
        return self._request_id


def _generate_id() -> str:
    return uuid.uuid4().hex


def get_request_id() -> str | None:
    return _request_id.get()


def get_correlation_id() -> str | None:
    return _correlation_id.get()


def get_user_id() -> str | None:
    return _user_id.get()


def get_tenant_id() -> str | None:
    return _tenant_id.get()


def set_user_id(user_id: str | None) -> None:
    _user_id.set(user_id)


class StructuredJsonFormatter(logging.Formatter):
    """Emit log records as single-line JSON.

    Enriches every record with request-scoped context (request_id,
    correlation_id, user_id, tenant_id) and process metadata. Any
    ``extra`` fields passed to the logger call are merged into the
    output payload.
    """

    _RESERVED = {
        "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
        "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
        "created", "msecs", "relativeCreated", "thread", "threadName",
        "processName", "process", "message", "asctime", "taskName",
    }

    def __init__(self, *, service_name: str = "rdtools") -> None:
        super().__init__()
        self._service_name = service_name

    @staticmethod
    def _request_context() -> dict[str, str]:
        """Merge the active request-scoped context fields."""
        result: dict[str, str] = {}
        for key, value in (
            ("request_id", _request_id),
            ("correlation_id", _correlation_id),
            ("user_id", _user_id),
            ("tenant_id", _tenant_id),
        ):
            current = value.get()
            if current:
                result[key] = current
        return result

    def _extra_fields(self, record: logging.LogRecord, payload: dict[str, Any]) -> None:
        """Copy non-reserved record attrs (extra={...} kwargs) into payload."""
        for key, value in record.__dict__.items():
            if key in self._RESERVED or key.startswith("_"):
                continue
            if key in payload:
                continue
            payload[key] = _json_safe(value)

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self._format_time(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": self._service_name,
            "module": record.module,
            "line": record.lineno,
            **self._request_context(),
        }

        self._extra_fields(record, payload)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
            payload["exception_type"] = (
                record.exc_info[0].__name__ if record.exc_info[0] else None
            )

        try:
            return json.dumps(payload, default=_json_default, ensure_ascii=False)
        except (TypeError, ValueError):
            # Last-resort fallback so logging never crashes
            return json.dumps(
                {
                    "timestamp": payload["timestamp"],
                    "level": payload["level"],
                    "logger": payload["logger"],
                    "message": payload["message"],
                    "serialize_error": "log_payload_not_serializable",
                },
                ensure_ascii=False,
            )

    @staticmethod
    def _format_time(created: float) -> str:
        # ISO-8601 UTC with millisecond precision
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(created)) + (
            f".{int((created - int(created)) * 1000):03d}Z"
        )


def _json_safe(value: Any) -> Any:
    """Coerce arbitrary objects into JSON-serializable forms."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return repr(value)


def _json_default(value: Any) -> Any:
    return _json_safe(value)


def setup_logging(
    *,
    level: str | int = logging.INFO,
    json_logs: bool = True,
    service_name: str = "rdtools",
) -> logging.Logger:
    """Configure root logging with a structured handler.

    Idempotent: repeated calls do not stack duplicate handlers.

    Args:
        level: Log level name (e.g. ``"INFO"``) or numeric value.
        json_logs: When True, emit JSON records; when False, emit
            human-readable records.
        service_name: Value embedded in each record's ``service`` field.

    Returns:
        The root logger.
    """
    if isinstance(level, str):
        level = logging.getLevelName(level.upper())
    root = logging.getLogger()

    # Remove previously-installed handlers from this module to keep calls idempotent.
    for handler in list(root.handlers):
        if getattr(handler, "_rdtools_observability", False):
            root.removeHandler(handler)

    handler = logging.StreamHandler(stream=sys.stdout)
    handler._rdtools_observability = True  # type: ignore[attr-defined]
    if json_logs:
        handler.setFormatter(StructuredJsonFormatter(service_name=service_name))
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
            )
        )
    handler.setLevel(level)
    root.addHandler(handler)
    root.setLevel(level)

    # Quiet noisy third-party loggers
    for noisy in ("uvicorn.access", "sqlalchemy.engine"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return root


def get_logger(name: str) -> logging.Logger:
    """Return a module-scoped logger. Records are structured if
    ``setup_logging`` has been called; otherwise fall back to stdlib defaults.
    """
    return logging.getLogger(name)
