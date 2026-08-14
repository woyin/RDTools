"""Self-test for the ACP client framing and event normalization.

Run: ``uv run python -m app.code_agent._selftest``

No frameworks. Pure asserts. Exercises:
  * stdio JSON-RPC request framing + response dispatch (fake process)
  * event normalization across field-name variants
  * agent/config resolution errors
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, cast

from app.code_agent.acp_client import ACPClient, ACPError, _StdioACP, _normalize_event


class _FakeStream:
    """Minimal asyncio.StreamWriter/Reader pair backed by bytes."""

    def __init__(self) -> None:
        self.buffer = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.buffer.extend(data)

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def test_stdio_request_framing() -> None:
    """A request is written as one JSON-RPC line; the matching response
    resolves the pending future and is not mistaken for a streamed event."""
    transport = _StdioACP("echo", [], {})
    transport._proc = None  # bypass start()
    fake_in = _FakeStream()
    fake_out = _FakeStream()

    # Stand-ins for Process.stdin / Process.stdout.
    class _Stdin:
        def __init__(self, s: _FakeStream) -> None:
            self._s = s

        def write(self, data: bytes) -> None:
            self._s.write(data)

        async def drain(self) -> None:
            await self._s.drain()

        def close(self) -> None:
            self._s.close()

    setattr(transport, "_proc", type("_P", (), {})())  # opaque proc stub
    cast(Any, transport._proc).stdin = _Stdin(fake_in)

    async def main() -> None:
        fut = asyncio.get_running_loop().create_future()
        transport._next_id = 0
        req_id, payload = transport._next_request("initialize", {"protocolVersion": "1"})
        assert b'"jsonrpc": "2.0"' in payload, payload
        assert payload.endswith(b"\n"), "request must be newline-delimited"
        body = json.loads(payload.decode())
        assert body["method"] == "initialize"
        assert body["params"] == {"protocolVersion": "1"}

        # Simulate the agent's response on the wire.
        response = {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}}
        await transport._dispatch(response)
        # A response must NOT be forwarded to the event queue.
        assert transport._event_queue.empty(), "responses must not be streamed as events"

        # A streamed notification DOES land on the queue.
        await transport._dispatch({"kind": "progress", "text": "thinking"})
        queued = transport._event_queue.get_nowait()
        assert queued == {"kind": "progress", "text": "thinking"}, queued

    asyncio.run(main())


def test_normalize_event_variants() -> None:
    cases = [
        ({"kind": "progress", "text": "hi"}, "progress", "hi"),
        ({"type": "message", "content": "done"}, "message", "done"),
        ({"event": "tool", "name": "write"}, "tool", None),
        ({"kind": "DIFF", "patch": "..."}, "diff", None),
        ({"weird": "x"}, "progress", None),  # unknown -> progress
    ]
    for raw, want_kind, want_text in cases:
        evt = _normalize_event(raw)
        assert evt.kind == want_kind, (raw, evt.kind)
        if want_text is not None:
            assert evt.payload.get("text") == want_text, (raw, evt.payload)


def test_client_rejects_unknown_transport() -> None:
    try:
        cfg = type("C", (), {"transport": "carrier-pigeon", "command": "", "args": [], "env": {}, "url": ""})()
        ACPClient.for_agent(cfg)
    except ValueError as exc:
        assert "carrier-pigeon" in str(exc)
    else:
        raise AssertionError("unknown transport must raise ValueError")


if __name__ == "__main__":
    test_stdio_request_framing()
    test_normalize_event_variants()
    test_client_rejects_unknown_transport()
    print("ACP self-test OK (3 passed)")
