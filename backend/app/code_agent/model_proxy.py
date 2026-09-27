"""Attempt-scoped OpenAI-compatible model credential proxy.

The coding container reaches this service over a unique Docker ``--internal``
network. This process has a second, egress-capable interface and forwards only
to its fixed, allowlisted HTTPS upstream. It does not follow redirects or
accept CONNECT/absolute-form proxy requests.
"""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import os
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_HEADER_BYTES = 64 * 1024
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_UPSTREAM_HEADER_BYTES = 64 * 1024
HOP_BY_HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "proxy-connection", "te", "trailer", "upgrade",
}


def validate_upstream_base_url(base_url: str, allowed_hosts: set[str]) -> tuple[str, int, str]:
    """Return (host, port, base_path) only for a plain HTTPS allowlisted origin."""
    parsed = urlsplit(base_url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (parsed.scheme != "https" or not host or parsed.username or parsed.password
            or parsed.query or parsed.fragment or host not in allowed_hosts):
        raise ValueError("model upstream must be an allowlisted HTTPS URL without credentials or query")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("model upstream must use an allowlisted DNS hostname")
    return host, parsed.port or 443, parsed.path.rstrip("/")


def authorization_is_valid(
    supplied: str | None, expected: str, expires_at: float, *, now: float | None = None,
) -> bool:
    """Validate a short-lived attempt token without leaking comparison detail."""
    current = time.time() if now is None else now
    if current >= expires_at:
        return False
    if not supplied or not supplied.startswith("Bearer "):
        return False
    return hmac.compare_digest(supplied[7:], expected)


async def resolve_public_addresses(host: str, port: int) -> list[tuple]:
    """Resolve once and reject the whole answer if any address is non-public."""
    loop = asyncio.get_running_loop()
    records = await asyncio.wait_for(
        loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout=10,
    )
    validate_public_address_records(records)
    return [
        (family, socktype, proto, sockaddr)
        for family, socktype, proto, _, sockaddr in records
    ]


def validate_public_address_records(records: list[tuple]) -> None:
    """Reject DNS answers containing even one private or special address."""
    if not records:
        raise ValueError("model upstream did not resolve")
    for record in records:
        sockaddr = record[4]
        try:
            parsed = ipaddress.ip_address(sockaddr[0])
        except ValueError as exc:
            raise ValueError("model upstream returned an invalid address") from exc
        if not parsed.is_global:
            raise ValueError("model upstream resolved to a non-public address")


@dataclass
class ModelProxy:
    upstream_base_url: str
    upstream_api_key: str
    allowed_hosts: set[str]
    attempt_token: str
    expires_at: float
    test_response: bool = False

    def __post_init__(self) -> None:
        self.allowed_hosts = {host.lower().rstrip(".") for host in self.allowed_hosts}
        self.host, self.port, self.base_path = validate_upstream_base_url(
            self.upstream_base_url, self.allowed_hosts,
        )

    async def start(self, host: str = "0.0.0.0", port: int = 8080) -> asyncio.Server:
        return await asyncio.start_server(self.handle, host, port, limit=MAX_HEADER_BYTES)

    async def handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
    ) -> None:
        try:
            raw_headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10)
            if len(raw_headers) > MAX_HEADER_BYTES:
                await self._reply(writer, 431, b"headers too large")
                return
            request_line, *header_lines = raw_headers[:-4].split(b"\r\n")
            method_b, target_b, _version = request_line.split(b" ", 2)
            method, target = method_b.decode("ascii"), target_b.decode("ascii")
            headers: dict[str, str] = {}
            for line in header_lines:
                if b":" not in line:
                    continue
                key, value = line.split(b":", 1)
                headers[key.decode("ascii").strip().lower()] = value.decode("latin-1").strip()
            if not authorization_is_valid(
                headers.get("authorization"), self.attempt_token, self.expires_at,
            ):
                await self._reply(writer, 401, b"attempt credential invalid or expired")
                return
            parsed_target = urlsplit(target)
            if (method not in {"GET", "POST", "DELETE"} or parsed_target.scheme
                    or parsed_target.netloc or not parsed_target.path.startswith("/v1/")
                    or ".." in parsed_target.path.split("/")):
                await self._reply(writer, 403, b"model proxy route denied")
                return
            try:
                content_length = int(headers.get("content-length", "0"))
            except ValueError:
                await self._reply(writer, 400, b"invalid content length")
                return
            if content_length < 0 or content_length > MAX_BODY_BYTES or "transfer-encoding" in headers:
                await self._reply(writer, 413, b"request body limit exceeded")
                return
            body = (
                await asyncio.wait_for(reader.readexactly(content_length), timeout=30)
                if content_length else b""
            )
            if self.test_response:
                await self._test_completion(writer, method, body)
                return
            await self._forward(writer, method, parsed_target.path, parsed_target.query,
                                headers, body)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError,
                UnicodeError, ValueError):
            try:
                await self._reply(writer, 400, b"invalid model request")
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            try:
                await self._reply(writer, 502, b"model upstream unavailable")
            except Exception:  # noqa: BLE001
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    async def _forward(
        self, client_writer: asyncio.StreamWriter, method: str, path: str, query: str,
        headers: dict[str, str], body: bytes,
    ) -> None:
        addresses = await resolve_public_addresses(self.host, self.port)
        family, socktype, proto, sockaddr = addresses[0]
        sock = socket.socket(family, socktype, proto)
        sock.setblocking(False)
        loop = asyncio.get_running_loop()
        upstream_writer: asyncio.StreamWriter | None = None
        try:
            await loop.sock_connect(sock, sockaddr)
            upstream_reader, upstream_writer = await asyncio.open_connection(
                sock=sock, ssl=ssl.create_default_context(), server_hostname=self.host,
            )

            suffix = path[len("/v1"):] if path.startswith("/v1/") else path
            upstream_path = f"{self.base_path}{suffix}"
            if query:
                upstream_path += f"?{query}"
            upstream_writer.write(f"{method} {upstream_path} HTTP/1.1\r\n".encode("ascii"))
            host_header = self.host if self.port == 443 else f"{self.host}:{self.port}"
            upstream_writer.write(f"Host: {host_header}\r\n".encode("ascii"))
            upstream_writer.write(
                f"Authorization: Bearer {self.upstream_api_key}\r\n".encode("latin-1")
            )
            for name, value in headers.items():
                if name in HOP_BY_HOP_HEADERS or name in {
                    "host", "authorization", "content-length", "transfer-encoding",
                }:
                    continue
                if "\r" not in value and "\n" not in value:
                    upstream_writer.write(f"{name}: {value}\r\n".encode("latin-1"))
            upstream_writer.write(
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            )
            if body:
                upstream_writer.write(body)
            await upstream_writer.drain()

            await self._relay_upstream_response(client_writer, upstream_reader)
        finally:
            if upstream_writer is not None:
                upstream_writer.close()
                try:
                    await upstream_writer.wait_closed()
                except (ConnectionError, OSError):
                    pass
            else:
                sock.close()

    async def _relay_upstream_response(
        self, client_writer: asyncio.StreamWriter, upstream_reader: asyncio.StreamReader,
    ) -> None:
        status_line = await asyncio.wait_for(upstream_reader.readline(), timeout=30)
        if len(status_line) > 8192 or not status_line.startswith(b"HTTP/"):
            raise ValueError("invalid upstream status")
        try:
            status_code = int(status_line.split(b" ", 2)[1])
        except (IndexError, ValueError) as exc:
            raise ValueError("invalid upstream status") from exc
        if 300 <= status_code < 400:
            # Never relay a Location header that could induce a private or
            # out-of-policy second request from an SDK.
            await self._reply(client_writer, 502, b"model upstream redirect denied")
            return

        upstream_headers: list[bytes] = []
        header_bytes = len(status_line)
        while True:
            line = await asyncio.wait_for(upstream_reader.readline(), timeout=30)
            header_bytes += len(line)
            if header_bytes > MAX_UPSTREAM_HEADER_BYTES:
                raise ValueError("upstream headers too large")
            if line in {b"\r\n", b"\n", b""}:
                break
            if b":" in line:
                name = line.split(b":", 1)[0].decode("latin-1").lower()
                if name not in HOP_BY_HOP_HEADERS:
                    upstream_headers.append(line.rstrip(b"\r\n"))
        client_writer.write(status_line)
        for line in upstream_headers:
            client_writer.write(line + b"\r\n")
        client_writer.write(b"Connection: close\r\n\r\n")
        await client_writer.drain()
        while chunk := await asyncio.wait_for(upstream_reader.read(65536), timeout=120):
            client_writer.write(chunk)
            await client_writer.drain()

    async def _test_completion(
        self, writer: asyncio.StreamWriter, method: str, body: bytes,
    ) -> None:
        try:
            payload = json.loads(body or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            await self._reply(writer, 400, b"invalid JSON")
            return
        if method != "POST" or not isinstance(payload, dict):
            await self._reply(writer, 405, b"method not allowed")
            return
        if payload.get("stream") is True:
            data = (
                b'data: {"id":"test","choices":[{"index":0,"delta":{"content":"ok"}}]}\n\n'
                b"data: [DONE]\n\n"
            )
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n")
            writer.write(b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            for boundary in (data[:47], data[47:]):
                writer.write(f"{len(boundary):X}\r\n".encode() + boundary + b"\r\n")
                await writer.drain()
                await asyncio.sleep(0.01)
            writer.write(b"0\r\n\r\n")
            await writer.drain()
            return
        response = json.dumps({
            "id": "test", "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
        }).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n")
        writer.write(f"Content-Length: {len(response)}\r\nConnection: close\r\n\r\n".encode())
        writer.write(response)
        await writer.drain()

    @staticmethod
    async def _reply(writer: asyncio.StreamWriter, code: int, body: bytes) -> None:
        text = {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
                405: "Method Not Allowed", 413: "Payload Too Large", 431: "Request Header Fields Too Large",
                502: "Bad Gateway"}.get(code, "Error")
        writer.write(f"HTTP/1.1 {code} {text}\r\n".encode())
        writer.write(b"Content-Type: text/plain\r\n")
        writer.write(f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode())
        writer.write(body)
        await writer.drain()


async def main() -> None:
    allowed_hosts = {
        host.strip().lower().rstrip(".")
        for host in os.environ.get("MODEL_PROXY_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }
    secret_path = os.environ.get("MODEL_PROXY_SECRET_FILE", "/run/secrets/model_api_key")
    with open(secret_path, encoding="utf-8") as secret_file:
        upstream_key = secret_file.read().strip()
    proxy = ModelProxy(
        upstream_base_url=os.environ["MODEL_PROXY_UPSTREAM_BASE_URL"],
        upstream_api_key=upstream_key,
        allowed_hosts=allowed_hosts,
        attempt_token=os.environ["MODEL_PROXY_ATTEMPT_TOKEN"],
        expires_at=float(os.environ["MODEL_PROXY_EXPIRES_AT"]),
        test_response=os.environ.get("MODEL_PROXY_TEST_RESPONSE") == "1",
    )
    server = await proxy.start()
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
