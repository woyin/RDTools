"""Pass/fail result cache for verify-all.sh gates.

Each full or partial verify run records the gates it *passed* (result,
duration, log summary) in eval-artifacts/gate-cache/<key>.json where
<key> is "<commit sha>" for a clean working tree and "<commit sha>-dirty"
otherwise. With --reuse, a gate that already passed for the same commit on
a clean working tree is not executed again; its cached result is reported
as reused. E2E results are spec-aware: a cached subset run never satisfies
a request for all specs.

Usage:
  gate-cache.py lookup <file> <gate> [--specs ALL | --specs "e2e/a.spec.ts ..."]
  gate-cache.py update <file> <gate> <seconds> <log-summary> [--specs ...]

lookup exits 0 and prints the cached duration when the gate may be reused,
exits 1 otherwise. Never errors on a malformed cache file: the cache is an
optimization, so lookup simply reports a miss.
"""

import json
import os
import sys
import time
from pathlib import Path


def _load(path: Path) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _store(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, path)


def _specs_from(argv: list[str]) -> list[str] | str:
    """--specs value normalized to 'ALL' or a sorted spec list."""
    if "--specs" not in argv:
        return "ALL"
    i = argv.index("--specs")
    rest = argv[i + 1 :]
    del argv[i:]
    if not rest or rest[0] == "ALL":
        return "ALL"
    return sorted(" ".join(rest).split())


def _covers(cached: list[str] | str, requested: list[str] | str) -> bool:
    if requested == "ALL":
        return cached == "ALL"
    if cached == "ALL":
        return True
    return set(requested) <= set(cached)


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    cmd, file, gate = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    argv = sys.argv[4:]

    if cmd == "lookup":
        entry = _load(file).get("gates", {}).get(gate)
        if not isinstance(entry, dict) or entry.get("status") != "pass":
            return 1
        if not _covers(entry.get("specs", "ALL"), _specs_from(list(argv))):
            return 1
        print(entry.get("seconds", "?"))
        return 0

    if cmd == "update":
        if len(argv) < 2:
            print("update needs <seconds> <log-summary>", file=sys.stderr)
            return 2
        specs = _specs_from(argv[2:])
        seconds, summary = argv[0], argv[1]
        data = _load(file)
        data.setdefault("gates", {})[gate] = {
            "status": "pass",
            "seconds": seconds,
            "log_summary": summary,
            "specs": specs,
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        _store(file, data)
        return 0

    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
