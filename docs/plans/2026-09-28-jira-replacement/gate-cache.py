"""Pass/fail result cache for verify-all.sh gates.

Each full or partial verify run records the gates it *passed* (result,
duration, log summary) in eval-artifacts/gate-cache/content-<hash>.json.
The key covers the selected worktree paths and their current bytes, including
uncommitted and untracked inputs. Docs-only changes outside the gate tools do
not invalidate it. E2E results are spec-aware: a cached subset run never
satisfies a request for all specs. LIVE results are never cached.

Usage:
  gate-cache.py content-key <repo-root>  # reads NUL-separated git paths on stdin
  gate-cache.py lookup <file> <gate> [--specs ALL | --specs "e2e/a.spec.ts ..."]
  gate-cache.py update <file> <gate> <seconds> <log-summary> [--specs ...]

lookup exits 0 and prints the cached duration when the gate may be reused,
exits 1 otherwise. Never errors on a malformed cache file: the cache is an
optimization, so lookup simply reports a miss.
"""

# verify-all.sh invokes this file with the system python3, which may predate
# PEP 604 (e.g. 3.9); annotations must stay lazily evaluated.
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import time
from pathlib import Path


def content_key(root: Path, paths: bytes) -> str:
    """Hash every selected path without treating whitespace as a separator.

    Git's ``hash-object --stdin-paths`` expects newline-separated paths, not
    the NUL-separated output from ``ls-files -z``. Consume the latter directly
    and stream each file here. Sorting/deduplication makes the key independent
    of index/untracked ordering. A version prefix retires the old incomplete
    hashes; missing tracked files and executable/symlink changes have distinct
    identities. Other read errors disable caching rather than hash partial data.
    """
    if paths and not paths.endswith(b"\0"):
        raise ValueError("expected NUL-terminated git paths")
    digest = hashlib.sha256(b"rdtools-gate-content-v2\0")
    for raw_path in sorted(set(paths.split(b"\0")) - {b""}):
        relative = Path(os.fsdecode(raw_path))
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("expected repository-relative git paths")
        path = root / relative
        digest.update(len(raw_path).to_bytes(8, "big"))
        digest.update(raw_path)
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            # An unstaged deletion remains in git ls-files --cached.
            digest.update(b"missing\0")
            continue
        if stat.S_ISLNK(mode):
            digest.update(b"symlink\0")
            digest.update(hashlib.sha256(os.fsencode(os.readlink(path))).digest())
        elif stat.S_ISREG(mode):
            digest.update(b"executable\0" if mode & 0o111 else b"file\0")
            file_hash = hashlib.sha256()
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    file_hash.update(chunk)
            digest.update(file_hash.digest())
        else:
            raise ValueError(f"unsupported cache input: {relative}")
    return digest.hexdigest()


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
    if len(sys.argv) == 3 and sys.argv[1] == "content-key":
        try:
            key = content_key(Path(sys.argv[2]), sys.stdin.buffer.read())
        except (OSError, ValueError) as error:
            print(f"Gate cache disabled: {error}", file=sys.stderr)
            return 1
        print(key)
        return 0
    if len(sys.argv) < 4:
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
