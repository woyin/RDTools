"""Tests for the in-memory token bucket rate limiter."""

import time

import pytest
from fastapi import HTTPException

from app.core.rate_limiter import (
    RATE_LIMITS,
    RateLimiter,
    TokenBucket,
    get_rate_limit,
)


def _make_request(auth: str | None = None, client_host: str = "1.2.3.4",
                  forwarded: str = ""):
    class Headers:
        def __init__(self, data: dict):
            self._data = data

        def get(self, key, default=None):
            return self._data.get(key, default)

    class Client:
        host = client_host

    class Request:
        headers = Headers({} if auth is None else {"authorization": auth})
        client = Client()

    req = Request()
    if forwarded:
        req.headers._data["x-forwarded-for"] = forwarded
    return req


class TestTokenBucket:
    def test_bucket_starts_full(self):
        bucket = TokenBucket(capacity=10, refill_rate=1.0)
        assert bucket.tokens == 10.0

    def test_consume_until_empty(self):
        bucket = TokenBucket(capacity=3, refill_rate=0.0)
        assert bucket.consume() is True
        assert bucket.consume() is True
        assert bucket.consume() is True
        assert bucket.consume() is False

    def test_consume_multiple_tokens(self):
        bucket = TokenBucket(capacity=5, refill_rate=0.0)
        assert bucket.consume(3) is True
        assert bucket.consume(2) is True
        assert bucket.consume(1) is False

    def test_refill_over_time(self):
        bucket = TokenBucket(capacity=10, refill_rate=10.0)
        bucket.tokens = 0
        bucket.last_refill = time.monotonic() - 1.0  # 1 second elapsed
        assert bucket.consume() is True  # refilled ~10 tokens
        assert bucket.tokens >= 9.0


class TestRateLimiter:
    def test_allows_within_limit(self):
        limiter = RateLimiter()
        req = _make_request()
        for _ in range(5):
            limiter.check(req, max_requests=5, window_seconds=60, endpoint="test")
        # No exception means OK

    def test_raises_when_exceeded(self):
        limiter = RateLimiter()
        req = _make_request()
        for _ in range(5):
            limiter.check(req, max_requests=5, window_seconds=60, endpoint="test")
        with pytest.raises(HTTPException) as excinfo:
            limiter.check(req, max_requests=5, window_seconds=60, endpoint="test")
        assert excinfo.value.status_code == 429
        assert "Retry-After" in excinfo.value.headers

    def test_separate_endpoints_are_independent(self):
        limiter = RateLimiter()
        req = _make_request()
        for _ in range(3):
            limiter.check(req, max_requests=3, window_seconds=60, endpoint="a")
        # Endpoint b is unaffected
        limiter.check(req, max_requests=3, window_seconds=60, endpoint="b")

    def test_separate_ips_are_independent(self):
        limiter = RateLimiter()
        for _ in range(3):
            limiter.check(_make_request(client_host="1.1.1.1"), max_requests=3, window_seconds=60, endpoint="x")
        # Different IP still allowed
        limiter.check(_make_request(client_host="2.2.2.2"), max_requests=3, window_seconds=60, endpoint="x")

    def test_user_scope_uses_token_prefix(self):
        limiter = RateLimiter()
        req = _make_request(auth="Bearer token1234")
        for _ in range(3):
            limiter.check(req, max_requests=3, window_seconds=60, endpoint="u", scope="user")
        with pytest.raises(HTTPException):
            limiter.check(req, max_requests=3, window_seconds=60, endpoint="u", scope="user")

    def test_forwarded_for_used_when_present(self):
        limiter = RateLimiter()
        req = _make_request(forwarded="10.0.0.1, 1.2.3.4")
        key = limiter._get_key(req)
        assert key == "ip:10.0.0.1"

    def test_missing_client_falls_back_to_unknown(self):
        limiter = RateLimiter()
        req = _make_request()
        req.client = None
        key = limiter._get_key(req)
        assert key == "ip:unknown"

    def test_cleanup_stale_buckets(self):
        limiter = RateLimiter()
        req = _make_request()
        limiter.check(req, max_requests=5, endpoint="cleanup")
        # Simulate a stale bucket
        key = "cleanup:ip:1.2.3.4"
        bucket = limiter._buckets[key]
        bucket.last_refill = time.monotonic() - 10000
        limiter._cleanup_stale_buckets(time.monotonic())
        assert key not in limiter._buckets


class TestRateLimitProfiles:
    def test_predefined_profiles_present(self):
        assert "auth_login" in RATE_LIMITS
        assert "ai_requests" in RATE_LIMITS
        assert "api_default" in RATE_LIMITS

    def test_get_rate_limit_known(self):
        cfg = get_rate_limit("auth_login")
        assert cfg["max_requests"] == 10

    def test_get_rate_limit_unknown_uses_default(self):
        cfg = get_rate_limit("nonexistent")
        assert cfg == RATE_LIMITS["api_default"]
