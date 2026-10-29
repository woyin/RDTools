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
    usage      — structured cumulative session usage from ACP session/update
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


def _decode_message(line: bytes) -> dict[str, Any] | None:
    """Decode one agent output line, ignoring blank and non-JSON lines."""
    line = line.strip()
    if not line:
        return None
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        logger.debug("ignoring non-json agent line: %s", line[:200])
        return None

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
        executor: Any = None,
        run_id: uuid.UUID | None = None,
        attempt: int = 1,
        workspace_path: str | None = None,
    ) -> None:
        self._command = command
        self._args = list(args)
        self._env = build_safe_process_env(env, extra_allowed_keys=allowed_env_keys)
        self._executor = executor
        self._run_id = run_id
        self._attempt = attempt
        self._workspace_path = workspace_path
        self._proc: asyncio.subprocess.Process | None = None
        self._exit_code: int | None = None
        self._transport_error: str | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._reader_task: asyncio.Task[None] | None = None
        self._event_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def start(self) -> None:
        if self._executor is not None:
            if self._run_id is None or self._workspace_path is None or self._attempt < 1:
                raise ACPError("container ACP requires a run, attempt, and workspace")
            await self._executor.start(
                run_id=self._run_id,
                attempt=self._attempt,
                workspace_path=self._workspace_path,
                command=self._command,
                args=self._args,
                env=self._env,
            )
            self._proc = self._executor.stdio_process
            if self._proc is None:
                await self._executor.cleanup()
                raise ACPError("container executor did not expose its ACP stream")
        else:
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
            await self._pump_messages(self._proc.stdout)
        except Exception as exc:  # noqa: BLE001
            logger.warning("stdio reader failed (%s)", type(exc).__name__)
        finally:
            await self._finish_event_stream()

    async def _pump_messages(self, stdout: asyncio.StreamReader) -> None:
        """Dispatch each newline-delimited JSON-RPC message until stdout closes."""
        while True:
            line = await stdout.readline()
            if not line:
                return
            message = _decode_message(line)
            if message is not None:
                await self._dispatch(message)

    async def _finish_event_stream(self) -> None:
        """Fail pending requests and signal end-of-stream when the reader stops."""
        try:
            await self._collect_exit_code()
        except Exception as exc:  # noqa: BLE001
            self._transport_error = f"ACP process exit status unavailable ({type(exc).__name__})"
        exit_error = self._transport_error or (
            f"ACP process exited before responding (code {self._exit_code})"
        )
        for future in self._pending.values():
            if not future.done():
                future.set_exception(ACPError(exit_error))
        self._pending.clear()
        # Signal end-of-stream to any prompt consumer.
        await self._event_queue.put(None)

    async def _collect_exit_code(self) -> None:
        """Record the transport exit code and any non-zero exit error."""
        if self._executor is not None:
            self._exit_code = await self._executor.wait()
        elif self._proc is not None:
            self._exit_code = await self._proc.wait()
        if self._exit_code != 0:
            self._transport_error = f"ACP process exited with code {self._exit_code}"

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
                if self._transport_error:
                    raise ACPError(self._transport_error)
                return
            yield item

    async def close(self) -> None:
        if self._executor is not None:
            await self._close_executor()
            return
        if self._reader_task:
            self._reader_task.cancel()
        if self._proc:
            await self._terminate_process()

    async def _close_executor(self) -> None:
        """Close the container transport, escalating to stop and then kill."""
        if self._proc and self._proc.stdin and not self._proc.stdin.is_closing():
            self._proc.stdin.close()
        if self._reader_task is not None and not self._reader_task.done():
            await self._await_reader_stop()
        elif self._proc is not None and self._proc.returncode is None:
            await self._executor.stop()
        await self._executor.cleanup()

    async def _await_reader_stop(self) -> None:
        """Wait for the reader task, stopping or killing the executor if it hangs."""
        assert self._reader_task is not None
        try:
            await asyncio.wait_for(asyncio.shield(self._reader_task), timeout=3)
        except TimeoutError:
            await self._executor.stop()
            try:
                await asyncio.wait_for(asyncio.shield(self._reader_task), timeout=5)
            except TimeoutError:
                await self._executor.kill()
                self._reader_task.cancel()
                await asyncio.gather(self._reader_task, return_exceptions=True)

    async def _terminate_process(self) -> None:
        """Terminate a local stdio process, killing it when it does not exit."""
        assert self._proc is not None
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
    def for_agent(
        cls, agent_cfg: Any, *, run_id: uuid.UUID | None = None,
        attempt: int = 1, workspace_path: str | None = None,
    ) -> "ACPClient":
        transport = agent_cfg.transport
        self = cls(transport)
        from app.core.config import get_settings

        settings = get_settings()
        executor_mode = settings.code_agent.executor_mode
        if transport == "stdio":
            allowed_keys = getattr(agent_cfg, "allowed_env_keys", None)
            executor = None
            if executor_mode == "container":
                from app.code_agent.executors.container import ContainerExecutor

                isolation = settings.code_agent.container
                model = settings.ai.providers.openai
                executor = ContainerExecutor(
                    image=isolation.image,
                    cpus=isolation.cpu_limit,
                    memory=isolation.memory_limit,
                    pids_limit=isolation.pids_limit,
                    network=isolation.network_mode,
                    allowed_egress_hosts=isolation.allowed_egress_hosts,
                    proxy_image=isolation.proxy_image,
                    model_upstream_base_url=(
                        model.api_base if isolation.network_mode == "restricted" else None
                    ),
                    model_upstream_api_key=(
                        model.api_key if isolation.network_mode == "restricted" else None
                    ),
                    model_name=model.model if isolation.network_mode == "restricted" else None,
                    egress_network=isolation.egress_network,
                    credential_ttl_seconds=isolation.credential_ttl_seconds,
                )
            elif executor_mode != "trusted_local":
                raise ValueError(f"unknown coding-agent executor mode: {executor_mode}")
            self._impl = _StdioACP(
                agent_cfg.command,
                agent_cfg.args,
                agent_cfg.env,
                allowed_env_keys=allowed_keys,
                executor=executor,
                run_id=run_id,
                attempt=attempt,
                workspace_path=workspace_path,
            )
        elif transport == "sse":
            if executor_mode == "container":
                raise ValueError("container executor only supports ACP stdio transport")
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
        completed = False
        async for raw in raw_stream:
            evt = _normalize_event(raw)
            yield evt
            if evt.kind == "done":
                completed = True
                return
        if not completed:
            exit_code = self._impl._exit_code if isinstance(self._impl, _StdioACP) else None
            raise ACPError(f"ACP stream ended without a done event (exit code {exit_code})")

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
    params = raw.get("params")
    update = params.get("update") if isinstance(params, dict) else None
    if (
        raw.get("method") == "session/update"
        and isinstance(update, dict)
        and update.get("sessionUpdate") == "usage_update"
    ):
        payload: dict[str, Any] = {"reporting_scope": "acp_session_cumulative"}
        for field in ("used", "size"):
            value = update.get(field)
            if type(value) is int and value >= 0:
                payload[field] = value
        if "cost" in update:
            cost = update.get("cost")
            if isinstance(cost, dict):
                payload["cost"] = {
                    "amount": cost.get("amount"),
                    "currency": cost.get("currency"),
                }
            else:
                payload["cost"] = {"amount": None, "currency": None}
        return ACPEvent(kind="usage", payload=payload)

    data = _unwrap_event(raw)
    return ACPEvent(kind=_infer_kind(data, raw), payload=_build_payload(data))
