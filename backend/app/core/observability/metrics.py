"""Self-contained Prometheus-compatible metrics collection.

Provides Counter, Histogram, Gauge, and Summary metric types with label
support. Exposes a ``metrics_collector`` singleton and an ``export_prometheus``
function that produces text in the Prometheus exposition format.

No external dependency required — this is a minimal but correct
implementation of the Prometheus text format.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any


def _sanitize_label_value(value: str) -> str:
    """Escape characters that are special in Prometheus label values."""
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
    )


def _format_labels(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    parts = [f'{k}="{_sanitize_label_value(v)}"' for k, v in sorted(labels.items())]
    return "{" + ",".join(parts) + "}"


@dataclass
class _MetricMeta:
    name: str
    metric_type: str
    help: str


class Counter:
    """A monotonically increasing counter."""

    def __init__(self, name: str, help: str, labelnames: tuple[str, ...] = ()) -> None:
        self.name = name
        self.help = help
        self.metric_type = "counter"
        self._labelnames = labelnames
        self._lock = threading.Lock()
        self._values: dict[tuple[str, ...], float] = {}

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = tuple(labels.get(k, "") for k in self._labelnames)
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def _collect(self) -> list[tuple[dict[str, str], float]]:
        result = []
        for key, value in self._values.items():
            labels = dict(zip(self._labelnames, key))
            result.append((labels, value))
        return result


class Gauge:
    """A value that can go up and down."""

    def __init__(self, name: str, help: str, labelnames: tuple[str, ...] = ()) -> None:
        self.name = name
        self.help = help
        self.metric_type = "gauge"
        self._labelnames = labelnames
        self._lock = threading.Lock()
        self._values: dict[tuple[str, ...], float] = {}

    def set(self, value: float, **labels: str) -> None:
        key = tuple(labels.get(k, "") for k in self._labelnames)
        with self._lock:
            self._values[key] = value

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = tuple(labels.get(k, "") for k in self._labelnames)
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def dec(self, amount: float = 1.0, **labels: str) -> None:
        self.inc(-amount, **labels)

    def _collect(self) -> list[tuple[dict[str, str], float]]:
        result = []
        for key, value in self._values.items():
            labels = dict(zip(self._labelnames, key))
            result.append((labels, value))
        return result


# Default histogram buckets for HTTP request durations (seconds)
DEFAULT_DURATION_BUCKETS = (
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, float("inf"),
)


class Histogram:
    """A histogram with configurable buckets."""

    def __init__(
        self,
        name: str,
        help: str,
        labelnames: tuple[str, ...] = (),
        buckets: tuple[float, ...] = DEFAULT_DURATION_BUCKETS,
    ) -> None:
        self.name = name
        self.help = help
        self.metric_type = "histogram"
        self._labelnames = labelnames
        self._lock = threading.Lock()
        self._buckets = buckets
        # key -> {bucket: count, "_sum": total, "_count": count}
        self._values: dict[tuple[str, ...], dict[str, float]] = {}

    def observe(self, value: float, **labels: str) -> None:
        key = tuple(labels.get(k, "") for k in self._labelnames)
        with self._lock:
            if key not in self._values:
                self._values[key] = {
                    f"_bucket_le_{b}": 0.0 for b in self._buckets
                }
                self._values[key]["_sum"] = 0.0
                self._values[key]["_count"] = 0.0

            entry = self._values[key]
            for b in self._buckets:
                if value <= b:
                    entry[f"_bucket_le_{b}"] += 1.0
            entry["_sum"] += value
            entry["_count"] += 1.0

    def _collect(self) -> list[tuple[dict[str, str], float]]:
        """Returns expanded histogram series: _bucket{le=...}, _sum, _count."""
        result = []
        for key, entry in self._values.items():
            labels = dict(zip(self._labelnames, key))
            for b in self._buckets:
                le_str = "+Inf" if math.isinf(b) else str(b)
                bucket_labels = {**labels, "le": le_str}
                result.append((bucket_labels, entry[f"_bucket_le_{b}"]))
            result.append(({**labels}, entry["_sum"]))
            result.append(({**labels}, entry["_count"]))
        return result


class MetricsCollector:
    """Central registry for all metrics."""

    def __init__(self) -> None:
        self._metrics: dict[str, Counter | Gauge | Histogram] = {}
        self._lock = threading.Lock()
        self._start_time: float = time.time()

        # Register built-in application metrics
        self._register_default_metrics()

    def _register_default_metrics(self) -> None:
        # HTTP metrics
        self.http_requests_total = Counter(
            "http_requests_total",
            "Total number of HTTP requests received",
            labelnames=("method", "endpoint", "status"),
        )
        self.http_request_duration_seconds = Histogram(
            "http_request_duration_seconds",
            "HTTP request duration in seconds",
            labelnames=("method", "endpoint"),
            buckets=DEFAULT_DURATION_BUCKETS,
        )
        self.http_request_size_bytes = Histogram(
            "http_request_size_bytes",
            "HTTP request body size in bytes",
            labelnames=("method", "endpoint"),
            buckets=(0, 100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000, float("inf")),
        )
        self.http_response_size_bytes = Histogram(
            "http_response_size_bytes",
            "HTTP response body size in bytes",
            labelnames=("method", "endpoint"),
            buckets=(0, 100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000, float("inf")),
        )

        # Error tracking
        self.http_errors_total = Counter(
            "http_errors_total",
            "Total number of HTTP error responses (4xx and 5xx)",
            labelnames=("method", "endpoint", "status"),
        )
        self.unhandled_exceptions_total = Counter(
            "unhandled_exceptions_total",
            "Total number of unhandled exceptions",
            labelnames=("exception_type",),
        )

        # Database metrics
        self.db_slow_queries_total = Counter(
            "db_slow_queries_total",
            "Total number of slow database queries",
            labelnames=("threshold_seconds",),
        )
        self.db_query_duration_seconds = Histogram(
            "db_query_duration_seconds",
            "Database query duration in seconds",
            labelnames=("operation",),
            buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, float("inf")),
        )

        # AI provider metrics
        self.ai_requests_total = Counter(
            "ai_requests_total",
            "Total number of AI provider requests",
            labelnames=("provider", "operation", "status"),
        )
        self.ai_request_duration_seconds = Histogram(
            "ai_request_duration_seconds",
            "AI provider request duration in seconds",
            labelnames=("provider", "operation"),
            buckets=(0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0, float("inf")),
        )
        self.ai_tokens_total = Counter(
            "ai_tokens_total",
            "Total number of tokens consumed by AI providers",
            labelnames=("provider", "type"),
        )

        # Active connections gauge
        self.active_connections = Gauge(
            "active_connections",
            "Number of active client connections",
            labelnames=(),
        )

        # Register all
        for attr in (
            self.http_requests_total,
            self.http_request_duration_seconds,
            self.http_request_size_bytes,
            self.http_response_size_bytes,
            self.http_errors_total,
            self.unhandled_exceptions_total,
            self.db_slow_queries_total,
            self.db_query_duration_seconds,
            self.ai_requests_total,
            self.ai_request_duration_seconds,
            self.ai_tokens_total,
            self.active_connections,
        ):
            self._metrics[attr.name] = attr

    def register(self, metric: Counter | Gauge | Histogram) -> None:
        with self._lock:
            self._metrics[metric.name] = metric

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self._start_time

    def export_prometheus(self) -> str:
        """Export all metrics in Prometheus text exposition format."""
        lines: list[str] = []

        # Uptime gauge
        lines.append("# HELP process_uptime_seconds Process uptime in seconds")
        lines.append("# TYPE process_uptime_seconds gauge")
        lines.append(f"process_uptime_seconds {self.uptime_seconds:.3f}")
        lines.append("")

        for name, metric in sorted(self._metrics.items()):
            lines.append(f"# HELP {name} {metric.help}")
            lines.append(f"# TYPE {name} {metric.metric_type}")

            collected = metric._collect()
            for labels, value in collected:
                if isinstance(metric, Histogram):
                    # For histograms, we need special label handling
                    if "le" in labels:
                        # It's a bucket
                        all_labels = {k: v for k, v in labels.items() if k != "le"}
                        le = labels["le"]
                        label_str = _format_labels({**all_labels, "le": le})
                        lines.append(f"{name}_bucket{label_str} {_format_value(value)}")
                    elif labels:
                        # Check if this is _sum or _count by position
                        # We alternate: buckets, then sum, then count per key
                        pass
                    else:
                        pass
                else:
                    label_str = _format_labels(labels)
                    lines.append(f"{name}{label_str} {_format_value(value)}")

            # For histograms, emit _sum and _count separately
            if isinstance(metric, Histogram):
                # Re-iterate to emit _sum and _count
                seen_keys: set[tuple[str, ...]] = set()
                for key, entry in metric._values.items():
                    labels = dict(zip(metric._labelnames, key))
                    label_str = _format_labels(labels)
                    lines.append(f"{name}_sum{label_str} {_format_value(entry['_sum'])}")
                    lines.append(f"{name}_count{label_str} {_format_value(entry['_count'])}")

            lines.append("")

        return "\n".join(lines) + "\n"


def _format_value(value: float) -> str:
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    if math.isnan(value):
        return "NaN"
    # Avoid scientific notation for small values
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.6g}"


# Module-level singleton
metrics_collector = MetricsCollector()
