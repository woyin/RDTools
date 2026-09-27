"""Unit tests for ``app.code_agent.acp_client``.

Exercises the stdio framing, SSE transport, event normalization and the
unified :class:`ACPClient` WITHOUT spawning real subprocesses or touching the
network — everything is driven through fake process/stream/HTTP objects, in
the same style as ``app/code_agent/_selftest.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid

import httpx
import pytest

from app.code_agent import acp_client as acp_mod
from app.code_agent.acp_client import (
    ACPClient,
    ACPError,
    ACPEvent,
    _normalize_event,
    _SSEACP,
    _StdioACP,
)

# ---------------------------------------------------------------------------
# Fake process / stream / HTTP stand-ins (no real subprocess, no network)
# ---------------------------------------------------------------------------


class _FakeStdin:
    """Stand-in for Process.stdin that just records written bytes."""

    def __init__(self) -> None:
        self.buffer = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.buffer.extend(data)

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class _ScriptedStream:
    """Stand-in for Process.stdout/stderr: scripted lines, then EOF or raise."""

    def __init__(self, chunks: list[bytes] | None = None, exc: Exception | None = None) -> None:
        self._chunks = list(chunks or [])
        self._exc = exc

    async def readline(self) -> bytes:
        if self._chunks:
            return self._chunks.pop(0)
        if self._exc is not None:
            raise self._exc
        return b""


class _FakeProc:
    """Stand-in for asyncio.subprocess.Process."""

    def __init__(
        self,
        *,
        stdout: _ScriptedStream | None = None,
        stderr: _ScriptedStream | None = None,
        terminate_raises: bool = False,
        kill_raises: Exception | None = None,
    ) -> None:
        self.stdin = _FakeStdin()
        self.stdout = stdout
        self.stderr = stderr
        self.terminated = 0
        self.killed = 0
        self._terminate_raises = terminate_raises
        self._kill_raises = kill_raises

    def terminate(self) -> None:
        self.terminated += 1
        if self._terminate_raises:
            raise RuntimeError("cannot terminate fake process")

    def kill(self) -> None:
        self.killed += 1
        if self._kill_raises is not None:
            raise self._kill_raises

    async def wait(self) -> int:
        return 0


class _FakeHTTPResponse:
    """Stand-in for an httpx.Response (non-streaming)."""

    def __init__(self, json_data=None, raise_exc: Exception | None = None) -> None:
        self._json = json_data
        self._raise = raise_exc

    def raise_for_status(self) -> None:
        if self._raise is not None:
            raise self._raise

    def json(self):
        return self._json


class _StreamResponse:
    """Stand-in for a streaming httpx.Response inside ``client.stream(...)``."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines

    def raise_for_status(self) -> None:
        pass

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class _StreamContext:
    def __init__(self, response: _StreamResponse) -> None:
        self._response = response

    async def __aenter__(self) -> _StreamResponse:
        return self._response

    async def __aexit__(self, *exc) -> bool:
        return False


class _FakeHTTPClient:
    """Stand-in for httpx.AsyncClient: records calls, never hits the network."""

    def __init__(self, response: _FakeHTTPResponse | None = None, lines: list[str] | None = None) -> None:
        self._response = response
        self._lines = lines or []
        self.posts: list[dict] = []
        self.streams: list[dict] = []
        self.closed = False

    async def post(self, url: str, headers=None, json=None) -> _FakeHTTPResponse:
        self.posts.append({"url": url, "headers": headers, "json": json})
        assert self._response is not None
        return self._response

    def stream(self, method: str, url: str, headers=None, json=None) -> _StreamContext:
        self.streams.append({"method": method, "url": url, "headers": headers, "json": json})
        return _StreamContext(_StreamResponse(self._lines))

    async def aclose(self) -> None:
        self.closed = True


class _RecordingImpl:
    """Stand-in ACP impl that records request() calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict | None]] = []

    async def request(self, method: str, params: dict | None = None) -> dict:
        self.calls.append((method, params))
        return {"ok": True}


class _FakeStdioImpl:
    """Stand-in stdio impl: records notify(), streams scripted events."""

    def __init__(self, events: list[dict]) -> None:
        self._events = events
        self.notified: list[tuple[str, dict | None]] = []

    async def notify(self, method: str, params: dict | None = None) -> None:
        self.notified.append((method, params))

    async def events(self):
        for evt in self._events:
            yield evt


class _AgentCfg:
    """Minimal stand-in for ACPAgentConfig."""

    def __init__(self, transport: str, command: str = "", args=None, env=None, url: str = "") -> None:
        self.transport = transport
        self.command = command
        self.args = args or []
        self.env = env or {}
        self.url = url


# ---------------------------------------------------------------------------
# _StdioACP: read loop, dispatch, framing, close
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stdio_read_loop_dispatches_responses_and_events() -> None:
    """Blank/non-JSON lines are skipped, responses resolve futures (success and
    error), unknown ids are ignored, notifications are queued, EOF terminates
    the stream with a None sentinel."""
    transport = _StdioACP("agent", [], {})
    loop = asyncio.get_running_loop()
    fut_ok = loop.create_future()
    fut_err = loop.create_future()
    transport._pending[1] = fut_ok
    transport._pending[2] = fut_err

    chunks = [
        b"\n",  # blank line -> skipped
        b"this is definitely not json\n",  # malformed -> skipped
        json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}).encode() + b"\n",
        json.dumps({"jsonrpc": "2.0", "id": 2, "error": {"code": -32000, "message": "boom"}}).encode() + b"\n",
        json.dumps({"jsonrpc": "2.0", "id": 999, "result": {}}).encode() + b"\n",  # unknown id
        json.dumps({"kind": "progress", "text": "thinking"}).encode() + b"\n",
        # then EOF (empty readline) -> break
    ]
    transport._proc = _FakeProc(stdout=_ScriptedStream(chunks))
    reader = asyncio.create_task(transport._read_loop())
    await asyncio.wait_for(reader, timeout=5)

    assert fut_ok.result() == {"ok": True}
    with pytest.raises(ACPError):
        fut_err.result()

    got: list[dict] = []

    async def consume() -> None:
        async for evt in transport.events():
            got.append(evt)

    await asyncio.wait_for(consume(), timeout=5)
    assert got == [{"kind": "progress", "text": "thinking"}]


@pytest.mark.asyncio
async def test_stdio_process_exit_rejects_pending_protocol_request() -> None:
    transport = _StdioACP("agent", [], {})
    transport._proc = _FakeProc(stdout=_ScriptedStream([]))
    reader = asyncio.create_task(transport._read_loop())
    with pytest.raises(ACPError, match="exited before responding"):
        await asyncio.wait_for(transport.request("initialize"), timeout=1)
    await asyncio.wait_for(reader, timeout=1)


@pytest.mark.asyncio
async def test_stdio_read_loop_swallows_reader_exception() -> None:
    """A broken reader must not crash the loop; consumers still get EOF."""
    transport = _StdioACP("agent", [], {})
    transport._proc = _FakeProc(stdout=_ScriptedStream([], exc=RuntimeError("pipe broke")))
    await asyncio.wait_for(asyncio.create_task(transport._read_loop()), timeout=5)

    got: list[dict] = []

    async def consume() -> None:
        async for evt in transport.events():
            got.append(evt)

    await asyncio.wait_for(consume(), timeout=5)
    assert got == []


@pytest.mark.asyncio
async def test_stdio_drain_stderr_reads_until_eof() -> None:
    transport = _StdioACP("agent", [], {})
    transport._proc = _FakeProc(
        stderr=_ScriptedStream([b"warning: something odd\n", b"another stderr line\n"])
    )
    await asyncio.wait_for(transport._drain_stderr(), timeout=5)


@pytest.mark.asyncio
async def test_stdio_request_and_notify_framing() -> None:
    """request() writes one JSON-RPC line and resolves on the matching id;
    notify() with no params omits the params key."""
    transport = _StdioACP("agent", [], {})
    proc = _FakeProc()
    transport._proc = proc

    async def resolve_soon(req_id: int) -> None:
        await asyncio.sleep(0)
        await transport._dispatch({"jsonrpc": "2.0", "id": req_id, "result": {"sessionId": "s1"}})

    task = asyncio.create_task(transport.request("session/start", {"cwd": "/tmp"}))
    await asyncio.wait_for(resolve_soon(1), timeout=5)
    result = await asyncio.wait_for(task, timeout=5)
    assert result == {"sessionId": "s1"}

    lines = proc.stdin.buffer.decode().splitlines()
    assert json.loads(lines[0]) == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "session/start",
        "params": {"cwd": "/tmp"},
    }

    await asyncio.wait_for(transport.notify("session/cancel"), timeout=5)
    assert json.loads(proc.stdin.buffer.decode().splitlines()[1]) == {
        "jsonrpc": "2.0",
        "method": "session/cancel",
    }

    await asyncio.wait_for(transport.notify("session/update", {"chunk": 1}), timeout=5)
    assert json.loads(proc.stdin.buffer.decode().splitlines()[2]) == {
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {"chunk": 1},
    }


@pytest.mark.asyncio
async def test_stdio_close_happy_path_terminates_and_waits() -> None:
    transport = _StdioACP("agent", [], {})
    proc = _FakeProc()
    transport._proc = proc
    await asyncio.wait_for(transport.close(), timeout=5)
    assert proc.terminated == 1
    assert proc.killed == 0
    assert proc.stdin.closed


@pytest.mark.asyncio
async def test_stdio_close_kill_fallback_when_terminate_fails() -> None:
    transport = _StdioACP("agent", [], {})
    proc = _FakeProc(terminate_raises=True)
    transport._proc = proc
    transport._reader_task = asyncio.create_task(asyncio.sleep(30))

    await asyncio.wait_for(transport.close(), timeout=5)

    assert proc.terminated == 1
    assert proc.killed == 1  # kill() fallback after terminate() raised
    assert proc.stdin.closed
    with contextlib.suppress(asyncio.CancelledError):
        await transport._reader_task
    assert transport._reader_task.cancelled()


@pytest.mark.asyncio
async def test_stdio_close_swallows_process_lookup_error() -> None:
    transport = _StdioACP("agent", [], {})
    proc = _FakeProc(terminate_raises=True, kill_raises=ProcessLookupError())
    transport._proc = proc

    # Must not raise even though both terminate() and kill() fail.
    await asyncio.wait_for(transport.close(), timeout=5)
    assert proc.killed == 1


# ---------------------------------------------------------------------------
# _SSEACP: handshake, request, SSE parsing (all against fake HTTP client)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sse_start_posts_initialize(monkeypatch) -> None:
    seen_urls: list[str] = []

    async def _ok_validate(url: str) -> None:
        seen_urls.append(url)

    monkeypatch.setattr(acp_mod, "validate_outbound_url", _ok_validate)

    sse = _SSEACP(
        "https://agent.example.com/",
        {"X-Api-Key": "k1", "Authorization": "Bearer t", "SOME_OTHER": "no"},
    )
    # Only x-* / authorization headers are forwarded.
    assert sse._headers == {"X-Api-Key": "k1", "Authorization": "Bearer t"}
    sse._client = _FakeHTTPClient(response=_FakeHTTPResponse(json_data={"ok": True}))

    await asyncio.wait_for(sse.start(), timeout=5)

    assert seen_urls == ["https://agent.example.com"]
    post = sse._client.posts[0]
    assert post["url"] == "https://agent.example.com/initialize"
    assert post["json"] == {"protocolVersion": "1"}
    assert post["headers"] == sse._headers


@pytest.mark.asyncio
async def test_sse_start_propagates_http_error(monkeypatch) -> None:
    async def _ok_validate(url: str) -> None:
        pass

    monkeypatch.setattr(acp_mod, "validate_outbound_url", _ok_validate)

    sse = _SSEACP("https://agent.example.com", {})
    err = httpx.HTTPStatusError(
        "boom",
        request=httpx.Request("POST", "https://agent.example.com/initialize"),
        response=httpx.Response(500),
    )
    sse._client = _FakeHTTPClient(response=_FakeHTTPResponse(raise_exc=err))
    with pytest.raises(httpx.HTTPStatusError):
        await asyncio.wait_for(sse.start(), timeout=5)


@pytest.mark.asyncio
async def test_sse_request_result_error_and_raw_variants() -> None:
    sse = _SSEACP("https://agent.example.com", {"X-A": "1"})
    client = _FakeHTTPClient(response=_FakeHTTPResponse(json_data={"result": {"sessionId": "s1"}}))
    sse._client = client

    out = await asyncio.wait_for(sse.request("session/start", {"cwd": "/w"}), timeout=5)
    assert out == {"sessionId": "s1"}
    assert client.posts[0]["url"] == "https://agent.example.com/session/start"
    assert client.posts[0]["json"] == {"cwd": "/w"}

    # Agent-level error envelope -> ACPError.
    client._response = _FakeHTTPResponse(json_data={"error": "denied"})
    with pytest.raises(ACPError, match="denied"):
        await asyncio.wait_for(sse.request("session/start", None), timeout=5)
    assert client.posts[1]["json"] == {}

    # Dict without "result" is returned as-is.
    client._response = _FakeHTTPResponse(json_data={"plain": True})
    out = await asyncio.wait_for(sse.request("health", None), timeout=5)
    assert out == {"plain": True}


@pytest.mark.asyncio
async def test_sse_prompt_stream_parses_sse_lines() -> None:
    sse = _SSEACP("https://agent.example.com", {})
    lines = [
        ": heartbeat",  # comment -> skipped
        "event: update",  # non-data field line -> ignored
        'data: {"kind": "progress", "text": "a"}',
        "",  # blank -> flush previous event
        "data: not-json-text",  # malformed -> wrapped as progress event
        "",
        'data: {"kind": "done", "text": "fin"}',  # no trailing blank -> final flush
    ]
    sse._client = _FakeHTTPClient(lines=lines)

    got: list[dict] = []

    async def consume() -> None:
        async for evt in sse.prompt_stream({"sessionId": "s", "prompt": "p"}):
            got.append(evt)

    await asyncio.wait_for(consume(), timeout=5)
    assert got == [
        {"kind": "progress", "text": "a"},
        {"kind": "progress", "text": "not-json-text"},
        {"kind": "done", "text": "fin"},
    ]
    call = sse._client.streams[0]
    assert call["method"] == "POST"
    assert call["url"] == "https://agent.example.com/session/prompt"
    assert call["json"] == {"sessionId": "s", "prompt": "p"}


# ---------------------------------------------------------------------------
# ACPClient: transport resolution and method delegation
# ---------------------------------------------------------------------------


def test_for_agent_resolves_stdio_and_sse_transports() -> None:
    stdio_cfg = _AgentCfg("stdio", command="/bin/agent", args=["--acp"], env={"K": "v"})
    client = ACPClient.for_agent(stdio_cfg)
    assert client.transport == "stdio"
    assert isinstance(client._impl, _StdioACP)

    sse_cfg = _AgentCfg("sse", url="https://agent.example.com/", env={"X-K": "v"})
    client = ACPClient.for_agent(sse_cfg)
    assert client.transport == "sse"
    assert isinstance(client._impl, _SSEACP)
    assert client._impl._url == "https://agent.example.com"  # trailing slash stripped


def test_container_executor_is_selected_explicitly(monkeypatch, tmp_path) -> None:
    from app.code_agent.executors.container import ContainerExecutor
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings.code_agent, "executor_mode", "container")
    monkeypatch.setattr(settings.code_agent.container, "image", "sandbox:test")
    client = ACPClient.for_agent(
        _AgentCfg("stdio", command="python3", args=["agent.py"]),
        run_id=uuid.uuid4(), attempt=3, workspace_path=str(tmp_path),
    )
    assert isinstance(client._impl, _StdioACP)
    assert isinstance(client._impl._executor, ContainerExecutor)
    assert client._impl._executor.image == "sandbox:test"
    assert client._impl._attempt == 3


def test_container_executor_rejects_sse_without_fallback(monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings().code_agent, "executor_mode", "container")
    with pytest.raises(ValueError, match="only supports ACP stdio"):
        ACPClient.for_agent(_AgentCfg("sse", url="https://agent.example.com"))


@pytest.mark.asyncio
async def test_container_start_error_never_falls_back_to_host_process(monkeypatch, tmp_path):
    from app.code_agent.executors.container import ContainerExecutor
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings().code_agent, "executor_mode", "container")

    async def fail_container_start(self, **kwargs):
        raise RuntimeError("container unavailable")

    local_starts = []

    async def unexpected_local_start(*args, **kwargs):
        local_starts.append(args)
        raise AssertionError("host process fallback was attempted")

    monkeypatch.setattr(ContainerExecutor, "start", fail_container_start)
    monkeypatch.setattr(acp_mod.asyncio, "create_subprocess_exec", unexpected_local_start)
    client = ACPClient.for_agent(
        _AgentCfg("stdio", command="host-agent"),
        run_id=uuid.uuid4(), attempt=1, workspace_path=str(tmp_path),
    )
    with pytest.raises(RuntimeError, match="container unavailable"):
        await client.__aenter__()
    assert local_starts == []


@pytest.mark.asyncio
async def test_client_initialize_delegates_per_transport() -> None:
    client = ACPClient("sse")
    impl = _RecordingImpl()
    client._impl = impl
    out = await asyncio.wait_for(client.initialize(), timeout=5)
    assert out == {"ok": True}
    assert impl.calls == [("initialize", None)]


@pytest.mark.asyncio
async def test_client_prompt_stdio_max_tokens_and_done_stops_stream() -> None:
    client = ACPClient("stdio")
    impl = _FakeStdioImpl(
        [
            {"kind": "progress", "text": "step"},
            {"kind": "done", "text": "fin"},
            {"kind": "message", "text": "must never be yielded"},
        ]
    )
    client._impl = impl

    got: list[ACPEvent] = []

    async def consume() -> None:
        async for evt in client.prompt("sess-1", "fix the bug", max_tokens=42):
            got.append(evt)

    await asyncio.wait_for(consume(), timeout=5)

    assert [e.kind for e in got] == ["progress", "done"]
    assert all(isinstance(e, ACPEvent) for e in got)
    method, params = impl.notified[0]
    assert method == "session/prompt"
    assert params == {"sessionId": "sess-1", "prompt": "fix the bug", "maxTokens": 42}


@pytest.mark.asyncio
async def test_client_prompt_sse_uses_prompt_stream() -> None:
    client = ACPClient("sse")
    impl = _SSEACP("https://agent.example.com", {})
    impl._client = _FakeHTTPClient(
        lines=['data: {"kind": "message", "text": "hi"}', "", 'data: {"kind": "done"}']
    )
    client._impl = impl

    got: list[ACPEvent] = []

    async def consume() -> None:
        async for evt in client.prompt("s", "go"):
            got.append(evt)

    await asyncio.wait_for(consume(), timeout=5)
    assert [e.kind for e in got] == ["message", "done"]
    assert impl._client.streams[0]["json"] == {"sessionId": "s", "prompt": "go"}


@pytest.mark.asyncio
async def test_client_cancel_sse_and_error_swallowed() -> None:
    client = ACPClient("sse")
    impl = _RecordingImpl()
    client._impl = impl
    await asyncio.wait_for(client.cancel("sess-9"), timeout=5)
    assert impl.calls == [("session/cancel", {"sessionId": "sess-9"})]

    class _BoomImpl:
        async def request(self, method: str, params: dict | None = None) -> dict:
            raise RuntimeError("nope")

    client._impl = _BoomImpl()
    # Cancel failures are logged and swallowed.
    await asyncio.wait_for(client.cancel("sess-9"), timeout=5)


# ---------------------------------------------------------------------------
# _normalize_event: envelope unwrapping + field fallbacks
# ---------------------------------------------------------------------------


def test_normalize_event_unwraps_event_and_data_envelopes() -> None:
    evt = _normalize_event({"event": {"kind": "tool", "name": "write"}})
    assert evt.kind == "tool"
    assert evt.payload == {"name": "write"}

    evt = _normalize_event({"data": {"kind": "error", "message": "bad thing"}})
    assert evt.kind == "error"
    assert evt.payload["text"] == "bad thing"  # "message" promoted to text


def test_normalize_event_unknown_kind_falls_back_to_progress() -> None:
    evt = _normalize_event({"kind": "teleport", "text": "x"})
    assert evt.kind == "progress"
    assert evt.payload["text"] == "x"


def test_normalize_event_content_promoted_to_text() -> None:
    evt = _normalize_event({"kind": "message", "content": "hello there"})
    assert evt.kind == "message"
    assert evt.payload["text"] == "hello there"


# ---------------------------------------------------------------------------
# Extra edge cases: close without a process, context manager, misc delegation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stdio_close_cancels_reader_without_process() -> None:
    transport = _StdioACP("agent", [], {})
    transport._reader_task = asyncio.create_task(asyncio.sleep(30))
    # No process was ever started; close() must still cancel the reader.
    await asyncio.wait_for(transport.close(), timeout=5)
    with contextlib.suppress(asyncio.CancelledError):
        await transport._reader_task
    assert transport._reader_task.cancelled()


@pytest.mark.asyncio
async def test_client_context_manager_delegates_start_and_close() -> None:
    started: list[bool] = []
    closed: list[bool] = []

    class _LifecycleImpl:
        async def start(self) -> None:
            started.append(True)

        async def close(self) -> None:
            closed.append(True)

    client = ACPClient("stdio")
    client._impl = _LifecycleImpl()
    async with client as c:
        assert c is client
    assert started == [True]
    assert closed == [True]


@pytest.mark.asyncio
async def test_client_initialize_stdio_sends_protocol_version() -> None:
    client = ACPClient("stdio")
    impl = _RecordingImpl()
    client._impl = impl
    out = await asyncio.wait_for(client.initialize(), timeout=5)
    assert out == {"ok": True}
    method, params = impl.calls[0]
    assert method == "initialize"
    assert params == {"protocolVersion": "1", "client": {"name": "rdtools"}}


@pytest.mark.asyncio
async def test_client_start_session_uses_result_or_fallback() -> None:
    client = ACPClient("stdio")

    impl = _RecordingImpl()

    async def _with_session(method: str, params: dict | None = None) -> dict:
        return {"sessionId": "from-agent"}

    impl.request = _with_session  # type: ignore[method-assign]
    client._impl = impl
    assert await asyncio.wait_for(client.start_session("/w"), timeout=5) == "from-agent"

    async def _without_session(method: str, params: dict | None = None) -> dict:
        return {}

    impl.request = _without_session  # type: ignore[method-assign]
    fallback = await asyncio.wait_for(client.start_session("/w"), timeout=5)
    assert fallback and fallback != "from-agent"  # generated uuid4


@pytest.mark.asyncio
async def test_client_cancel_stdio_notifies() -> None:
    client = ACPClient("stdio")
    impl = _StdioACP("agent", [], {})
    proc = _FakeProc()
    impl._proc = proc
    client._impl = impl
    await asyncio.wait_for(client.cancel("sess-2"), timeout=5)
    body = json.loads(proc.stdin.buffer.decode().splitlines()[0])
    assert body == {
        "jsonrpc": "2.0",
        "method": "session/cancel",
        "params": {"sessionId": "sess-2"},
    }


def test_for_agent_unknown_transport_raises() -> None:
    with pytest.raises(ValueError, match="smoke-signal"):
        ACPClient.for_agent(_AgentCfg("smoke-signal"))


@pytest.mark.asyncio
async def test_sse_close_closes_http_client() -> None:
    sse = _SSEACP("https://agent.example.com", {})
    fake = _FakeHTTPClient()
    sse._client = fake
    await asyncio.wait_for(sse.close(), timeout=5)
    assert fake.closed


def test_normalize_event_unwraps_jsonrpc_params_envelope() -> None:
    raw = {"method": "session/event", "params": {"kind": "diff", "patch": "+x"}}
    evt = _normalize_event(raw)
    assert evt.kind == "diff"
    assert evt.payload == {"patch": "+x"}


def test_normalize_event_accepts_only_structured_acp_usage_update() -> None:
    event = _normalize_event({
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {
            "sessionId": "session-1",
            "update": {
                "sessionUpdate": "usage_update",
                "used": 120,
                "size": 4096,
                "cost": {"amount": 0.42, "currency": "USD"},
            },
        },
    })

    assert event.kind == "usage"
    assert event.payload == {
        "used": 120,
        "size": 4096,
        "cost": {"amount": 0.42, "currency": "USD"},
        "reporting_scope": "acp_session_cumulative",
    }


def test_normalize_event_does_not_trust_free_text_or_unstructured_usage() -> None:
    text_claim = _normalize_event({
        "method": "session/event",
        "params": {"kind": "message", "text": "usage: 120 tokens; cost USD 9.99"},
    })
    fake_kind = _normalize_event({"kind": "usage", "text": "cost USD 999"})

    assert text_claim.kind == "message"
    assert fake_kind.kind == "progress"


# ---------------------------------------------------------------------------
# R21: safe process environment isolation
# ---------------------------------------------------------------------------


def test_build_safe_process_env_strips_host_database_and_secret_sentinels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R21: Host database, JWT, admin tokens and arbitrary sensitive vars are not inherited."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://app:secret@db:5432/rdtools")
    monkeypatch.setenv("SECRET_KEY", "super-sensitive-jwt-signing-secret")
    monkeypatch.setenv("JWT_SECRET", "another-jwt-secret")
    monkeypatch.setenv("ADMIN_TOKEN", "admin-master-bearer-token")
    monkeypatch.setenv("POSTGRES_PASSWORD", "dbpassword123")
    monkeypatch.setenv("RDTOOLS_APP_SECRET_KEY", "app-secret-12345")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_publish_credential_do_not_leak")
    monkeypatch.setenv("MY_RANDOM_HOST_SECRET", "hidden-secret")
    monkeypatch.setenv("PATH", "/usr/local/bin:/usr/bin:/bin")

    safe_env = acp_mod.build_safe_process_env()

    assert "PATH" in safe_env
    assert "DATABASE_URL" not in safe_env
    assert "SECRET_KEY" not in safe_env
    assert "JWT_SECRET" not in safe_env
    assert "ADMIN_TOKEN" not in safe_env
    assert "POSTGRES_PASSWORD" not in safe_env
    assert "RDTOOLS_APP_SECRET_KEY" not in safe_env
    assert "GITHUB_TOKEN" not in safe_env
    assert "MY_RANDOM_HOST_SECRET" not in safe_env


def test_build_safe_process_env_inherits_allowed_system_and_model_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R21: Model access credentials and essential execution variables can be inherited."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", "/home/developer")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key-12345")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-test-key-67890")

    safe_env = acp_mod.build_safe_process_env()

    assert safe_env["PATH"] == "/usr/bin:/bin"
    assert safe_env["HOME"] == "/home/developer"
    assert safe_env["LANG"] == "en_US.UTF-8"
    assert safe_env["ANTHROPIC_API_KEY"] == "sk-ant-test-key-12345"
    assert safe_env["OPENAI_API_KEY"] == "sk-proj-test-key-67890"


def test_build_safe_process_env_respects_extra_allowed_keys_for_trusted_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R21: Trusted local mode can explicitly allow additional harmless host variables."""
    monkeypatch.setenv("CUSTOM_TOOL_ROOT", "/opt/custom_tools")
    monkeypatch.setenv("DATABASE_URL", "postgres://leak:me@localhost/db")

    safe_env = acp_mod.build_safe_process_env(
        extra_allowed_keys=["CUSTOM_TOOL_ROOT", "DATABASE_URL"]
    )

    assert safe_env.get("CUSTOM_TOOL_ROOT") == "/opt/custom_tools"
    # Even if explicitly listed in extra_allowed_keys, forbidden database secrets are rejected!
    assert "DATABASE_URL" not in safe_env


def test_build_safe_process_env_rejects_forbidden_configured_secrets_without_leaking_value() -> None:
    """R21: Explicit configuration cannot inject forbidden infrastructure secrets, and exceptions never print the secret value."""
    secret_value = "super_classified_password_xyz999"
    with pytest.raises(ValueError) as excinfo:
        acp_mod.build_safe_process_env(
            configured_env={"DATABASE_URL": secret_value}
        )

    err_msg = str(excinfo.value)
    assert "DATABASE_URL" in err_msg
    assert secret_value not in err_msg  # Never leaks secret in message!


def test_stdio_acp_forwards_safe_env_to_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """R21: _StdioACP builds child env using safe process environment."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/db")
    monkeypatch.setenv("PATH", "/bin:/usr/bin")
    stdio = _StdioACP(
        "agent",
        ["--acp"],
        {"AGENT_SPECIFIC_VAR": "value1"},
        allowed_env_keys=["SOME_EXTRA_VAR"],
    )
    assert "DATABASE_URL" not in stdio._env
    assert stdio._env.get("PATH") == "/bin:/usr/bin"
    assert stdio._env.get("AGENT_SPECIFIC_VAR") == "value1"
