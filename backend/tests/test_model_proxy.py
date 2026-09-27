"""Repeatable policy and HTTP tests for the attempt-scoped model proxy."""

from __future__ import annotations

import asyncio
import json
import socket
import time

import pytest

from app.code_agent.model_proxy import (
    ModelProxy,
    authorization_is_valid,
    validate_public_address_records,
    validate_upstream_base_url,
)


@pytest.mark.parametrize(
    "base_url, allowed_hosts",
    [
        ("http://api.openai.com/v1", {"api.openai.com"}),
        ("https://evil.example/v1", {"api.openai.com"}),
        ("https://user:pass@api.openai.com/v1", {"api.openai.com"}),
        ("https://api.openai.com/v1?key=secret", {"api.openai.com"}),
        ("https://127.0.0.1/v1", {"127.0.0.1"}),
    ],
)
def test_model_upstream_requires_allowlisted_https_origin(base_url, allowed_hosts):
    with pytest.raises(ValueError):
        validate_upstream_base_url(base_url, allowed_hosts)


def test_model_upstream_preserves_only_fixed_origin_and_base_path():
    assert validate_upstream_base_url(
        "https://API.OPENAI.COM/v1/", {"api.openai.com"},
    ) == ("api.openai.com", 443, "/v1")


def test_attempt_credentials_are_scoped_and_expire():
    now = time.time()
    assert authorization_is_valid("Bearer token-a", "token-a", now + 10, now=now)
    assert not authorization_is_valid("Bearer token-a", "token-b", now + 10, now=now)
    assert not authorization_is_valid("Bearer token-a", "token-a", now, now=now)
    assert not authorization_is_valid("token-a", "token-a", now + 10, now=now)
    assert not authorization_is_valid(None, "token-a", now + 10, now=now)


def test_dns_answers_must_all_be_public():
    def record(address: str) -> tuple:
        return (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))

    validate_public_address_records([record("8.8.8.8")])
    for private_address in ("127.0.0.1", "10.0.0.2", "169.254.169.254", "::1"):
        with pytest.raises(ValueError, match="non-public"):
            validate_public_address_records([record("8.8.8.8"), record(private_address)])


async def _send_request(port: int, token: str, *, path: str = "/v1/chat/completions"):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    payload = json.dumps({"model": "test", "stream": True}).encode()
    writer.write(
        f"POST {path} HTTP/1.1\r\nHost: model-proxy\r\n"
        f"Authorization: Bearer {token}\r\nContent-Length: {len(payload)}\r\n"
        "Connection: close\r\n\r\n".encode()
        + payload
    )
    await writer.drain()
    response = await reader.read()
    writer.close()
    await writer.wait_closed()
    return response


@pytest.mark.asyncio
async def test_controlled_proxy_returns_streaming_model_response_and_rejects_other_attempt():
    now = time.time()
    proxy_a = ModelProxy(
        upstream_base_url="https://api.openai.com/v1",
        upstream_api_key="platform-secret-never-sent-to-agent",
        allowed_hosts={"api.openai.com"},
        attempt_token="attempt-a",
        expires_at=now + 60,
        test_response=True,
    )
    server_a = await proxy_a.start(port=0)
    port_a = server_a.sockets[0].getsockname()[1]
    proxy_b = ModelProxy(
        upstream_base_url="https://api.openai.com/v1",
        upstream_api_key="platform-secret-never-sent-to-agent",
        allowed_hosts={"api.openai.com"},
        attempt_token="attempt-b",
        expires_at=now + 60,
        test_response=True,
    )
    server_b = await proxy_b.start(port=0)
    port_b = server_b.sockets[0].getsockname()[1]
    try:
        response = await _send_request(port_a, "attempt-a")
        assert response.startswith(b"HTTP/1.1 200 OK")
        assert b"transfer-encoding: chunked" in response.lower()
        assert b"data: [DONE]" in response
        assert b"platform-secret-never-sent-to-agent" not in response

        cross_attempt = await _send_request(port_b, "attempt-a")
        assert cross_attempt.startswith(b"HTTP/1.1 401 Unauthorized")
        denied_route = await _send_request(port_a, "attempt-a", path="http://169.254.169.254/")
        assert denied_route.startswith(b"HTTP/1.1 403 Forbidden")
    finally:
        server_a.close()
        server_b.close()
        await server_a.wait_closed()
        await server_b.wait_closed()


@pytest.mark.asyncio
async def test_private_upstream_redirect_is_rejected_without_forwarding_location():
    proxy = ModelProxy(
        upstream_base_url="https://api.openai.com/v1",
        upstream_api_key="platform-secret",
        allowed_hosts={"api.openai.com"},
        attempt_token="attempt-a",
        expires_at=time.time() + 60,
    )
    upstream = asyncio.StreamReader()
    upstream.feed_data(
        b"HTTP/1.1 302 Found\r\n"
        b"Location: http://169.254.169.254/latest/meta-data/\r\n"
        b"Content-Length: 0\r\n\r\n"
    )
    upstream.feed_eof()

    class CapturedWriter:
        def __init__(self) -> None:
            self.data = bytearray()

        def write(self, data: bytes) -> None:
            self.data.extend(data)

        async def drain(self) -> None:
            return None

    client = CapturedWriter()
    await proxy._relay_upstream_response(client, upstream)  # type: ignore[arg-type]
    response = bytes(client.data)
    assert response.startswith(b"HTTP/1.1 502 Bad Gateway")
    assert b"Location:" not in response
    assert b"169.254.169.254" not in response
