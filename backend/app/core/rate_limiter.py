"""In-memory token bucket rate limiter for FastAPI.

Provides per-IP and per-user rate limiting without external dependencies (Redis).
Suitable for single-instance deployments. For multi-instance, replace with Redis-backed limiter.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field

from fastapi import HTTPException, Request, status


@dataclass
class TokenBucket:
    """Token bucket for rate limiting."""
    capacity: int
    refill_rate: float  # tokens per second
    tokens: float = field(init=False)
    last_refill: float = field(init=False)

    def __post_init__(self):
        self.tokens = float(self.capacity)
        self.last_refill = time.monotonic()

    def consume(self, tokens: int = 1) -> bool:
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
        self.last_refill = now

        if self.tokens >= tokens:
            self.tokens -= tokens
            return True
        return False


class RateLimiter:
    """In-memory rate limiter with configurable buckets per endpoint group."""

    def __init__(self):
        self._buckets: dict[str, TokenBucket] = defaultdict(lambda: TokenBucket(capacity=100, refill_rate=10.0))
        self._cleanup_interval = 300  # seconds
        self._last_cleanup = time.monotonic()

    def _get_key(self, request: Request, scope: str = "ip") -> str:
        """Extract rate limit key from request."""
        if scope == "user":
            # Try to extract user ID from authorization header
            auth = request.headers.get("authorization", "")
            if auth.startswith("Bearer "):
                return f"user:{auth[7:40]}"  # Use token prefix as key
        # Fall back to IP
        forwarded = request.headers.get("x-forwarded-for", "")
        ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")
        return f"ip:{ip}"

    def check(
        self,
        request: Request,
        *,
        max_requests: int = 100,
        window_seconds: float = 60.0,
        scope: str = "ip",
        endpoint: str = "global",
    ) -> None:
        """Check rate limit. Raises HTTP 429 if exceeded."""
        key = f"{endpoint}:{self._get_key(request, scope)}"
        refill_rate = max_requests / window_seconds

        # Create or update bucket
        if key not in self._buckets:
            self._buckets[key] = TokenBucket(capacity=max_requests, refill_rate=refill_rate)

        bucket = self._buckets[key]

        # Periodically clean up stale buckets
        now = time.monotonic()
        if now - self._last_cleanup > self._cleanup_interval:
            self._cleanup_stale_buckets(now)
            self._last_cleanup = now

        if not bucket.consume():
            retry_after = int((1 - bucket.tokens) / bucket.refill_rate) + 1
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="请求过于频繁，请稍后再试",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(max_requests),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(int(time.time()) + retry_after),
                },
            )

    def _cleanup_stale_buckets(self, now: float):
        """Remove buckets that haven't been used recently."""
        stale_keys = [
            k for k, v in self._buckets.items()
            if now - v.last_refill > self._cleanup_interval * 2
        ]
        for k in stale_keys:
            del self._buckets[k]


# Global rate limiter instance
rate_limiter = RateLimiter()

# Predefined rate limit profiles
RATE_LIMITS = {
    "auth_login": {"max_requests": 10, "window_seconds": 300, "scope": "ip"},
    "auth_register": {"max_requests": 5, "window_seconds": 3600, "scope": "ip"},
    "auth_password_change": {"max_requests": 10, "window_seconds": 300, "scope": "user"},
    "ai_requests": {"max_requests": 30, "window_seconds": 60, "scope": "user"},
    "api_default": {"max_requests": 120, "window_seconds": 60, "scope": "ip"},
    "search": {"max_requests": 30, "window_seconds": 60, "scope": "user"},
    "webhook": {"max_requests": 60, "window_seconds": 60, "scope": "ip"},
}


def get_rate_limit(endpoint: str) -> dict:
    """Get rate limit configuration for an endpoint."""
    return RATE_LIMITS.get(endpoint, RATE_LIMITS["api_default"])
