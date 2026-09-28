"""Mock ACP coding agent for tests.

Speaks the same line-delimited JSON-RPC subset the real client uses:
  - initialize -> result {protocolVersion}
  - session/start -> result {sessionId}
  - session/prompt (notification) -> streams notifications, then done

Behavior is controlled by the ``RDTOOLS_MOCK_MODE`` env var:
  * ``ok``   — write a file change into cwd and stream: progress, tool,
    message, diff, done (default)
  * ``hang`` — emit one progress then block forever (for timeout test)
  * ``slow`` — emit progress slowly so cancellation can interrupt (for cancel test)
  * ``usage`` — emit cumulative structured ACP usage and a misleading text claim

Run directly: ``python -m app.code_agent._mock_agent``
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any


def _send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def _notify(params: dict) -> None:
    _send({"jsonrpc": "2.0", "method": "session/event", "params": params})


def _respond(req_id: int, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "result": result})


def _handle_prompt(mode: str) -> None:
    """Stream the session/prompt behavior for the configured mock mode."""
    if mode == "ok":
        _notify({"kind": "progress", "text": "reading files"})
        _notify({"kind": "tool", "name": "read_file", "path": "README.md"})
        # Make a real change so diff capture works.
        with open("README.md", "a") as f:
            f.write("\n# Mock agent edit\n")
        _notify({"kind": "tool", "name": "write_file", "path": "new_file.py"})
        with open("new_file.py", "w") as f:
            f.write("print('hi')\n")
        _notify({"kind": "diff", "text": "--- a/README.md\n+++ b/README.md"})
        _notify({"kind": "message", "text": "added a file and edited README"})
        _notify({"kind": "done", "text": "completed: added new_file.py and edited README"})
    elif mode == "hang":
        _notify({"kind": "progress", "text": "thinking"})
        time.sleep(60)
    elif mode == "slow":
        _notify({"kind": "progress", "text": "step 1"})
        time.sleep(30)
        _notify({"kind": "done", "text": "late"})
    elif mode == "usage":
        for amount in (0.10, 0.42):
            _send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": "mock-session-1",
                    "update": {
                        "sessionUpdate": "usage_update",
                        "used": 120,
                        "size": 4096,
                        "cost": {"amount": amount, "currency": "USD"},
                    },
                },
            })
        _notify({"kind": "message", "text": "usage: cost USD 7000.00"})
        _notify({"kind": "done", "text": "finished; reported cost USD 999.99"})
    elif mode == "secret":
        _notify({"kind": "progress", "text": "writing a credential fixture"})
        with open("secrets.py", "w", encoding="utf-8") as handle:
            handle.write('API_KEY = "' + "T" * 24 + '"\n')
        _notify({"kind": "tool", "name": "write_file", "path": "secrets.py"})
        _notify({"kind": "done", "text": "wrote a synthetic credential fixture"})


def _handle_message(msg: Any, mode: str, cwd: str) -> str:
    """Dispatch a single JSON-RPC message; returns the (possibly updated) cwd."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}
    if method == "initialize":
        _respond(req_id, {"protocolVersion": "1", "server": {"name": "mock-agent"}})
    elif method == "session/start":
        scwd = params.get("cwd", cwd)
        if scwd and os.path.isdir(scwd):
            os.chdir(scwd)
            cwd = scwd
        _respond(req_id, {"sessionId": "mock-session-1", "cwd": cwd})
    elif method == "session/prompt":
        capture_path = os.environ.get("RDTOOLS_MOCK_CAPTURE_PROMPT")
        if capture_path:
            with open(capture_path, "w", encoding="utf-8") as captured:
                json.dump(params, captured, ensure_ascii=False, sort_keys=True)
        _handle_prompt(mode)
    elif method == "session/cancel":
        _respond(req_id, {"cancelled": True})
    return cwd


def main() -> None:
    mode = os.environ.get("RDTOOLS_MOCK_MODE", "ok")
    cwd = os.getcwd()
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        cwd = _handle_message(msg, mode, cwd)


if __name__ == "__main__":
    main()
