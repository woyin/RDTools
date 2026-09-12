"""Complete, stable repository change snapshots (P01).

Captures every difference between an explicit base revision and the current
worktree: committed, staged, unstaged, untracked, deleted and renamed files.
Content digests are computed over the FULL file content; display text may be
truncated but never replaces the digest. Binary and oversized files are
flagged, never silently inlined. Path escapes outside the workspace are
rejected.

This is the evidence source for approval-gated diffs — reviewing
``git diff HEAD`` fragments alone misses committed and untracked changes.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
from dataclasses import dataclass, field
from typing import Any

from app.core.observability.logging import get_logger

logger = get_logger("app.ai.agents.change_snapshot")

DEFAULT_MAX_FILE_BYTES = 200_000
DEFAULT_MAX_FILES = 500
_BINARY_SNIFF_BYTES = 8_192


class PathEscapeError(ValueError):
    """A reported path escapes the workspace directory."""


def _safe_join(workspace: str, path: str) -> str:
    """Join and verify the resolved path stays inside the workspace."""
    if path.startswith("/") or "\\" in path or ".." in path.split("/"):
        raise PathEscapeError(f"路径逃逸被拒绝: {path}")
    resolved = os.path.realpath(os.path.join(workspace, path))
    root = os.path.realpath(workspace)
    if not resolved.startswith(root + os.sep) and resolved != root:
        raise PathEscapeError(f"路径逃逸被拒绝: {path}")
    return resolved


async def _git(args: list[str], cwd: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=cwd,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out.decode(errors="replace")


def _is_binary(data: bytes) -> bool:
    return b"\0" in data[:_BINARY_SNIFF_BYTES]


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class SnapshotFile:
    path: str
    change: str  # added | modified | deleted | renamed | untracked
    binary: bool = False
    truncated: bool = False
    size: int = 0
    sha256: str | None = None  # digest over the FULL content (existing files)
    display_text: str | None = None  # truncated preview for text files
    old_path: str | None = None  # renames

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "change": self.change,
            "binary": self.binary,
            "truncated": self.truncated,
            "size": self.size,
            "sha256": self.sha256,
            "display_text": self.display_text,
            "old_path": self.old_path,
        }


@dataclass
class ChangeSnapshot:
    base_revision: str
    head_revision: str | None = None
    files: list[SnapshotFile] = field(default_factory=list)
    omitted: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_revision": self.base_revision,
            "head_revision": self.head_revision,
            "files": [entry.to_dict() for entry in self.files],
            "omitted": self.omitted,
        }


async def capture_change_snapshot(
    workspace: str,
    base_revision: str | None = None,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
) -> ChangeSnapshot:
    """Capture a full change snapshot between ``base_revision`` and worktree.

    ``base_revision=None`` derives the base from the clone's root commit
    (the entire sandbox history). Untracked new files, committed-but-unpushed
    changes, staged and unstaged edits are all included: the snapshot answers
    "what is different from the base", not "what the last diff command
    printed".
    """
    snapshot = ChangeSnapshot(base_revision=base_revision or "")

    rc, head = await _git(["rev-parse", "HEAD"], workspace)
    snapshot.head_revision = head.strip() if rc == 0 else None
    if base_revision is None:
        rc, root = await _git(
            ["rev-list", "--max-parents=0", "HEAD"], workspace
        )
        if rc != 0 or not root.strip():
            return snapshot
        base_revision = root.strip().splitlines()[0]
        snapshot.base_revision = base_revision

    # Working tree vs base: committed + staged + unstaged (not untracked).
    rc, out = await _git(
        ["diff", "--name-status", "-z", base_revision], workspace
    )
    entries: list[tuple[str, str, str | None]] = []
    if rc == 0:
        tokens = [t for t in out.split("\0") if t]
        i = 0
        while i < len(tokens):
            meta = tokens[i]
            code = meta[0]
            if code == "R" or code == "C":
                old_path, new_path = tokens[i + 1], tokens[i + 2]
                entries.append((new_path, "renamed", old_path))
                i += 3
            else:
                path = tokens[i + 1]
                change = {
                    "A": "added",
                    "M": "modified",
                    "D": "deleted",
                }.get(code, "modified")
                entries.append((path, change, None))
                i += 2

    # Untracked files are new files as far as the base is concerned.
    rc, untracked = await _git(
        ["ls-files", "--others", "--exclude-standard", "-z"], workspace
    )
    if rc == 0:
        for path in [p for p in untracked.split("\0") if p]:
            entries.append((path, "added", None))

    seen: set[str] = set()
    for path, change, old_path in entries:
        if path in seen:
            continue
        seen.add(path)
        if len(snapshot.files) + len(snapshot.omitted) >= max_files:
            snapshot.omitted.append({"path": path, "reason": "file_limit"})
            continue

        entry = SnapshotFile(path=path, change=change, old_path=old_path)

        if change == "deleted":
            snapshot.files.append(entry)
            continue

        try:
            full_path = _safe_join(workspace, path)
        except PathEscapeError as exc:
            snapshot.omitted.append({"path": path, "reason": str(exc)})
            continue

        if not os.path.isfile(full_path) or os.path.islink(full_path):
            snapshot.omitted.append({"path": path, "reason": "not_a_regular_file"})
            continue

        with open(full_path, "rb") as handle:
            data = handle.read()

        entry.size = len(data)
        entry.binary = _is_binary(data)
        # The digest always covers the FULL content; only the display text
        # is truncated for review ergonomics.
        entry.sha256 = hashlib.sha256(data).hexdigest()
        if entry.binary:
            entry.display_text = None
            entry.truncated = len(data) > max_file_bytes
        elif len(data) > max_file_bytes:
            entry.truncated = True
            entry.display_text = data[:max_file_bytes].decode(errors="replace")
        else:
            entry.display_text = data.decode(errors="replace")
        snapshot.files.append(entry)

    return snapshot
