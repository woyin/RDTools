"""Minimal Agent Client Protocol (ACP) client.

ACP is a JSON-RPC 2.0 protocol for talking to coding agents (Claude Code,
Codex CLI, etc.). Two transports are supported:

* ``stdio`` — spawn the agent as a subprocess and exchange newline-delimited
  JSON-RPC messages over stdin/stdout. This is how most local coding agents
  are driven (e.g. ``claude --acp``).
* ``sse`` — talk to an already-running agent server over HTTP+SSE (the
  request goes via POST, the streamed response comes back on the SSE channel).

This client is intentionally small: it implements only the messages we need —
``initialize``, ``session/start``, ``session/prompt`` (with streaming events),
``session/cancel``, and ``shutdown``. It returns an async iterator of events.

The protocol is provider-agnostic; concrete agents expose a thin adapter that
maps their native streaming events onto the ACP event kinds we persist:

    progress   — free-form progress text from the agent
    tool       — the agent invoked a tool (read/write file, run command, ...)
    message    — a natural-language message emitted to the user
    diff       — a code diff produced by the agent (final or incremental)
    error      — a non-fatal error reported by the agent
    done       — terminal event carrying the agent's final summary

 ponytail: only stdio + sse transports supported; add websocket later if an
 agent needs bidirectional streaming beyond request/SSE.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.outbound_http import validate_outbound_url

from app.core.observability.logging import get_logger

logger = get_logger("app.code_agent.acp_client")

ACP_PROTOCOL_VERSION = "1"

# Safe host environment keys permitted to be inherited into the child process.
ALLOWED_HOST_ENV_KEYS: frozenset[str] = frozenset({
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "LC_MESSAGES",
    "TMPDIR",
    "TEMP",
    "TMP",
    "SYSTEMROOT",
    "COMSPEC",
    "PATHEXT",
    "TERM",
    "TZ",
})

# Model access credentials that may be inherited from host if present, or injected.
ALLOWED_MODEL_ENV_KEYS: frozenset[str] = frozenset({
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "GEMINI_API_KEY",
    "MISTRAL_API_KEY",
    "OLLAMA_HOST",
})

# Sensitive keys that must NEVER be passed to coding agent child processes.
FORBIDDEN_CONFIG_KEYS: frozenset[str] = frozenset({
    "SECRET_KEY",
    "DATABASE_URL",
    "JWT_SECRET",
    "ADMIN_TOKEN",
    "REDIS_URL",
    "POSTGRES_PASSWORD",
    "RDTOOLS_APP_SECRET_KEY",
    "RDTOOLS_JWT_SECRET",
    "RDTOOLS_ADMIN_PASSWORD",
})

FORBIDDEN_KEY_PATTERNS: tuple[str, ...] = (
    "SECRET_KEY",
    "JWT_SECRET",
    "DATABASE_URL",
    "POSTGRES_PASSWORD",
    "REDIS_URL",
    "ADMIN_PASSWORD",
    "ADMIN_TOKEN",
)


def is_forbidden_env_key(key: str) -> bool:
    """Check if an environment variable key is considered sensitive application infrastructure."""
    upper = key.upper()
    if upper in FORBIDDEN_CONFIG_KEYS:
        return True
    return any(pattern in upper for pattern in FORBIDDEN_KEY_PATTERNS)


def build_safe_process_env(
    configured_env: dict[str, str] | None = None,
    *,
    extra_allowed_keys: list[str] | set[str] | None = None,
    inherit_host: bool = True,
) -> dict[str, str]:
    """Construct a clean, minimal environment dictionary for child process execution (R21).

    - Strips host application database, JWT, admin tokens and RDTools secrets.
    - Limits host inheritance to an explicit allowlist (PATH, HOME, etc.) plus
      optional model credentials or explicitly allowed keys.
    - Merges configured agent-specific environment variables, rejecting forbidden keys
      without leaking secret values in exceptions or logs.
    """
    safe_env: dict[str, str] = {}

    if inherit_host:
        allowed_keys = set(ALLOWED_HOST_ENV_KEYS) | set(ALLOWED_MODEL_ENV_KEYS)
        if extra_allowed_keys:
            allowed_keys |= set(extra_allowed_keys)

        for key in allowed_keys:
            if is_forbidden_env_key(key):
                continue
            val = os.environ.get(key)
            if val is not None:
                safe_env[key] = val

    if configured_env:
        for key, val in configured_env.items():
            if is_forbidden_env_key(key):
                # Detect forbidden configuration without leaking any secret values!
                raise ValueError(
                    f"Forbidden environment variable '{key}' cannot be passed to coding agent process"
                )
            safe_env[key] = val

    return safe_env


@dataclass
class ACPEvent:
    """One streamed event from a coding-agent session."""

    kind: str  # progress | tool | message | diff | error | done
    payload: dict[str, Any]


class ACPError(RuntimeError):
    """Raised when the agent returns an error or the transport fails."""


# ---------------------------------------------------------------------------
# stdio transport
# ---------------------------------------------------------------------------


class _StdioACP:
    """Drive a coding agent over stdio (newline-delimited JSON-RPC)."""

    def __init__(
        self,
        command: str,
        args: list[str],
        env: dict[str, str],
        *,
        allowed_env_keys: list[str] | None = None,
    ) -> None:
        self._command = command
        self._args = list(args)
        self._env = build_safe_process_env(env, extra_allowed_keys=allowed_env_keys)
        self._proc: asyncio.subprocess.Process | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._reader_task: asyncio.Task[None] | None = None
        self._event_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def start(self) -> None:
        self._proc = await asyncio.create_subprocess_exec(
            self._command,
            *self._args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self._env,
        )
        self._reader_task = asyncio.create_task(self._read_loop())
        # Drain stderr to logs so it does not block the agent.
        asyncio.create_task(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        while True:
            line = await self._proc.stderr.readline()
            if not line:
                return
            logger.debug("agent stderr: %s", line.decode(errors="replace").rstrip())

    async def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    logger.debug("ignoring non-json agent line: %s", line[:200])
                    continue
                await self._dispatch(msg)
        except Exception as exc:  # noqa: BLE001
            logger.warning("stdio reader failed: %s", exc)
        finally:
            # Signal end-of-stream to any prompt consumer.
            await self._event_queue.put(None)

    async def _dispatch(self, msg: dict[str, Any]) -> None:
        # JSON-RPC response: resolve a pending request.
        if "id" in msg and ("result" in msg or "error" in msg):
            fut = self._pending.pop(msg["id"], None)
            if fut and not fut.done():
                if "error" in msg:
                    fut.set_exception(ACPError(str(msg["error"])))
                else:
                    fut.set_result(msg.get("result", {}))
            return
        # Otherwise it is a streamed notification (event).
        await self._event_queue.put(msg)

    def _next_request(
        self, method: str, params: dict[str, Any] | None = None
    ) -> tuple[int, bytes]:
        self._next_id += 1
        req_id = self._next_id
        body = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            body["params"] = params
        return req_id, (json.dumps(body) + "\n").encode()

    async def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self._proc is not None and self._proc.stdin is not None
        req_id, payload = self._next_request(method, params)
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        self._proc.stdin.write(payload)
        await self._proc.stdin.drain()
        return await fut

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        self._proc.stdin.write((json.dumps(body) + "\n").encode())
        await self._proc.stdin.drain()

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        while True:
            item = await self._event_queue.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
        if self._proc:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=5)
            except Exception:  # noqa: BLE001
                try:
                    self._proc.kill()
                except ProcessLookupError:
                    pass


# ---------------------------------------------------------------------------
# sse transport
# ---------------------------------------------------------------------------


class _SSEACP:
    """Drive a coding agent over HTTP POST + Server-Sent Events."""

    def __init__(self, url: str, env: dict[str, str]) -> None:
        self._url = url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(600.0), follow_redirects=False)
        self._headers = {k: v for k, v in env.items() if k.lower().startswith("x-") or k.lower() == "authorization"}

    async def start(self) -> None:
        await validate_outbound_url(self._url)
        # Health/initialize handshake.
        r = await self._client.post(
            f"{self._url}/initialize",
            headers=self._headers,
            json={"protocolVersion": ACP_PROTOCOL_VERSION},
        )
        r.raise_for_status()

    async def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        r = await self._client.post(
            f"{self._url}/{method}",
            headers=self._headers,
            json=params or {},
        )
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict) and data.get("error"):
            raise ACPError(str(data["error"]))
        return data.get("result", data)

    async def prompt_stream(self, payload: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        async with self._client.stream(
            "POST", f"{self._url}/session/prompt", headers=self._headers, json=payload
        ) as r:
            r.raise_for_status()
            event: dict[str, Any] = {}
            async for line in r.aiter_lines():
                if not line:
                    if event:
                        yield event
                        event = {}
                    continue
                if line.startswith(":"):  # comment/heartbeat
                    continue
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    try:
                        event = json.loads(raw)
                    except json.JSONDecodeError:
                        event = {"kind": "progress", "text": raw}
            if event:
                yield event

    async def close(self) -> None:
        await self._client.aclose()


# ---------------------------------------------------------------------------
# Unified client
# ---------------------------------------------------------------------------


class ACPClient:
    """Provider-agnostic ACP client.

    Usage::

        async with ACPClient.for_agent(agent_cfg) as client:
            await client.initialize()
            session_id = await client.start_session(cwd)
            async for event in client.prompt(session_id, "add a login page"):
                ...
    """

    _impl: _StdioACP | _SSEACP

    def __init__(self, transport: str) -> None:
        self.transport = transport

    @classmethod
    def for_agent(cls, agent_cfg: Any) -> "ACPClient":
        transport = agent_cfg.transport
        self = cls(transport)
        if transport == "stdio":
            allowed_keys = getattr(agent_cfg, "allowed_env_keys", None)
            self._impl = _StdioACP(
                agent_cfg.command,
                agent_cfg.args,
                agent_cfg.env,
                allowed_env_keys=allowed_keys,
            )
        elif transport == "sse":
            self._impl = _SSEACP(agent_cfg.url, agent_cfg.env)
        else:
            raise ValueError(f"unknown ACP transport: {transport}")
        return self

    async def __aenter__(self) -> "ACPClient":
        await self._impl.start()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._impl.close()

    async def initialize(self) -> dict[str, Any]:
        if self.transport == "stdio":
            return await self._impl.request(
                "initialize",
                {"protocolVersion": ACP_PROTOCOL_VERSION, "client": {"name": "rdtools"}},
            )
        return await self._impl.request("initialize")

    async def start_session(self, cwd: str) -> str:
        result = await self._impl.request("session/start", {"cwd": cwd})
        return result.get("sessionId") or str(uuid.uuid4())

    async def prompt(
        self, session_id: str, text: str, *, max_tokens: int = 0
    ) -> AsyncIterator[ACPEvent]:
        """Stream events for one prompt. Maps raw agent events to ACPEvent."""
        params: dict[str, Any] = {"sessionId": session_id, "prompt": text}
        if max_tokens:
            params["maxTokens"] = max_tokens
        if isinstance(self._impl, _SSEACP):
            raw_stream = self._impl.prompt_stream(params)
        else:
            await self._impl.notify("session/prompt", params)
            raw_stream = self._impl.events()
        async for raw in raw_stream:
            evt = _normalize_event(raw)
            yield evt
            if evt.kind == "done":
                return

    async def cancel(self, session_id: str) -> None:
        try:
            if isinstance(self._impl, _StdioACP):
                await self._impl.notify("session/cancel", {"sessionId": session_id})
            else:
                await self._impl.request("session/cancel", {"sessionId": session_id})
        except Exception as exc:  # noqa: BLE001
            logger.debug("cancel failed (ignored): %s", exc)


def _unwrap_event(raw: dict[str, Any]) -> dict[str, Any]:
    """Unwrap one level of JSON-RPC / event / data envelope."""
    if isinstance(raw.get("params"), dict) and "method" in raw:
        return raw["params"]
    for key in ("event", "data"):
        if isinstance(raw.get(key), dict):
            return raw[key]
    return raw


def _infer_kind(data: dict[str, Any], raw: dict[str, Any]) -> str:
    """Resolve the event kind from common framing keys."""
    kind = str(
        data.get("kind")
        or data.get("type")
        or data.get("event")
        or raw.get("kind")
        or "progress"
    ).lower()
    return kind if kind in {"progress", "tool", "message", "diff", "error", "done"} else "progress"


def _build_payload(data: dict[str, Any]) -> dict[str, Any]:
    """Strip framing keys and copy a text fallback into the payload."""
    payload = {k: v for k, v in data.items() if k not in {"kind", "type", "event"}}
    for source, target in (("content", "text"), ("message", "text")):
        if "text" not in payload and source in data:
            payload[target] = data[source]
    return payload


def _normalize_event(raw: dict[str, Any]) -> ACPEvent:
    """Best-effort normalization of agent events into ACPEvent.

    Agents differ in framing: some send ``{"kind": "tool", ...}`` directly,
    others wrap the event under a JSON-RPC notification's ``params`` (or under
    ``event``/``data``). We unwrap one level before normalizing.
    """
    data = _unwrap_event(raw)
    return ACPEvent(kind=_infer_kind(data, raw), payload=_build_payload(data))
