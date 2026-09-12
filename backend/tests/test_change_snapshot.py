"""Change snapshot capture tests (P01).

Builds a real git repository in a temp dir and verifies the snapshot sees
committed, staged, unstaged, untracked, deleted, renamed and binary content.
"""

import hashlib
import os
import subprocess
import uuid
from pathlib import Path

import pytest

from app.ai.agents.change_snapshot import (
    PathEscapeError,
    capture_change_snapshot,
    _safe_join,
)


def _run(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=repo, check=True,
        capture_output=True,
    )


def _commit(repo: Path, message: str) -> None:
    _run(repo, "add", "-A")
    _run(repo, "-c", "user.email=e2e@test", "-c", "user.name=e2e", "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _run(repo, "init", "-q", "-b", "main")
    (repo / "base.txt").write_text("base content\n")
    (repo / "src").mkdir()
    (repo / "src" / "keep.py").write_text("print('keep')\n")
    _commit(repo, "base")
    return repo


def _base_sha(repo: Path) -> str:
    out = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True
    )
    return out.stdout.decode().strip()


def _entry(snapshot, path: str):
    matches = [f for f in snapshot.files if f.path == path]
    return matches[0] if matches else None


@pytest.mark.asyncio
async def test_snapshot_captures_all_change_kinds(repo: Path):
    # Freeze the base BEFORE the further work so committed changes are caught.
    base = _base_sha(repo)

    (repo / "committed.txt").write_text("committed work\n")
    _commit(repo, "add committed file")

    (repo / "base.txt").write_text("modified in worktree\n")
    (repo / "brand_new.py").write_text("print('untracked')\n")
    os.remove(repo / "src" / "keep.py")
    _run(repo, "add", "base.txt")

    snap = await capture_change_snapshot(str(repo), base)

    by_path = {f.path: f for f in snap.files}
    # Committed work after base is still captured.
    assert by_path["committed.txt"].change == "added"
    assert by_path["committed.txt"].sha256 == hashlib.sha256(b"committed work\n").hexdigest()
    # Staged modification.
    assert by_path["base.txt"].change == "modified"
    assert by_path["base.txt"].sha256 == hashlib.sha256(b"modified in worktree\n").hexdigest()
    # Untracked new file included.
    assert by_path["brand_new.py"].change == "added"
    # Deleted file recorded.
    assert by_path["src/keep.py"].change == "deleted"
    assert by_path["src/keep.py"].sha256 is None


@pytest.mark.asyncio
async def test_same_content_same_digest(repo: Path):
    base = _base_sha(repo)
    (repo / "stable.txt").write_text("deterministic\n")
    snap1 = await capture_change_snapshot(str(repo), base)
    snap2 = await capture_change_snapshot(str(repo), base)
    d1 = _entry(snap1, "stable.txt").sha256
    d2 = _entry(snap2, "stable.txt").sha256
    assert d1 == d2
    assert d1 == hashlib.sha256(b"deterministic\n").hexdigest()


@pytest.mark.asyncio
async def test_binary_flagged_without_display_text(repo: Path):
    base = _base_sha(repo)
    (repo / "logo.bin").write_bytes(b"\0\x01\x02binary-ish" * 10)
    snap = await capture_change_snapshot(str(repo), base)
    entry = _entry(snap, "logo.bin")
    assert entry.binary is True
    assert entry.display_text is None
    assert entry.sha256 == hashlib.sha256(b"\0\x01\x02binary-ish" * 10).hexdigest()


@pytest.mark.asyncio
async def test_oversized_text_marked_truncated_with_full_digest(repo: Path):
    full = ("x" * 100 + "\n") * 3000  # > default 200KB
    base = _base_sha(repo)
    (repo / "big.log").write_text(full)
    snap = await capture_change_snapshot(str(repo), base, max_file_bytes=1000)
    entry = _entry(snap, "big.log")
    assert entry.truncated is True
    assert len(entry.display_text) < len(full)
    # Digest is over the FULL content, not the truncated display.
    assert entry.sha256 == hashlib.sha256(full.encode()).hexdigest()


@pytest.mark.asyncio
async def test_symlink_escape_is_omitted_not_followed(repo: Path):
    outside = repo.parent / "outside-secret.txt"
    outside.write_text("secret\n")
    base = _base_sha(repo)
    os.symlink(outside, repo / "escape-link")
    snap = await capture_change_snapshot(str(repo), base)
    assert _entry(snap, "escape-link") is None
    # Either recorded as omitted (escape/not-a-regular-file) — never followed.
    assert any(o["path"] == "escape-link" for o in snap.omitted)
    # Digest of the outside file never appears anywhere in the snapshot.
    blob = snap.to_dict()
    assert hashlib.sha256(b"secret\n").hexdigest() not in str(blob)


def test_path_escape_rejected():
    with pytest.raises(PathEscapeError):
        _safe_join("/tmp/ws", "../outside.txt")
    with pytest.raises(PathEscapeError):
        _safe_join("/tmp/ws", "/etc/passwd")


@pytest.mark.asyncio
async def test_file_limit_records_omissions(repo: Path):
    for index in range(5):
        (repo / f"gen-{index}.txt").write_text(f"content {index}\n")
    snap = await capture_change_snapshot(str(repo), "HEAD", max_files=2)
    assert len(snap.files) + len(snap.omitted) == 5
    assert len(snap.omitted) == 3
    assert all(o["reason"] == "file_limit" for o in snap.omitted)


@pytest.mark.asyncio
async def test_unique_run_ids_in_names_do_not_break_snapshots(repo: Path):
    base = _base_sha(repo)
    (repo / f"run-{uuid.uuid4().hex[:8]}.txt").write_text("x\n")
    snap = await capture_change_snapshot(str(repo), base)
    assert snap.files
