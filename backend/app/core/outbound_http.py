"""Network boundary validation for user-configured outbound HTTP targets."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import SplitResult, urlsplit


def _validate_target(url: str) -> tuple[str, SplitResult]:
    """Validate scheme/credentials/localhost and return (hostname, parsed URL)."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("出站 URL 必须使用 http 或 https")
    if parsed.username or parsed.password:
        raise ValueError("出站 URL 不允许包含用户凭据")
    hostname = parsed.hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(".localhost"):
        raise ValueError("出站 URL 不允许指向本地或私有网络")
    return hostname, parsed


def _reject_non_global(addresses: list) -> None:
    """Raise if resolution failed or any address is not globally routable."""
    if not addresses:
        raise ValueError("出站 URL 域名无法解析")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("出站 URL 不允许指向本地或私有网络")


async def validate_outbound_url(url: str) -> None:
    """Reject URLs that can reach local, private, or metadata networks."""
    hostname, parsed = _validate_target(url)
    try:
        addresses = await asyncio.to_thread(
            socket.getaddrinfo,
            hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise ValueError("出站 URL 域名无法解析") from exc
    _reject_non_global(addresses)
