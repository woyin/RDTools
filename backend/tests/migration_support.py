"""Shared, cross-process cache of alembic-built SQLite databases.

Every migration test needs a database already at its parent revision; each
test used to rebuild its own prefix chain from empty (a ~2s alembic run per
test, with ~17 distinct parent revisions per session). This module walks the
real migration chain once per migration-set (empty -> head, snapshotting
every revision state, see tests/_migration_chain_walk.py) into a shared
on-disk cache keyed by the content hash of alembic/env.py plus
alembic/versions/*.py. ``copy`` hands every test a fresh file of the
snapshot at the revision it asks for, so a test only executes the migrations
between its parent revision and the revision it actually studies. The shared
cache also means parallel xdist workers do not each rebuild the chain: the
first one builds under a lock, the rest reuse the snapshots.

``copy`` writes a fresh file per test, so seeding rows or upgrading further
cannot contaminate later tests. At least one full from-empty
upgrade-to-head-plus-check test remains uncached on purpose
(test_actor_foundation_migration).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]

_WALK_SCRIPT = Path(__file__).resolve().parent / "_migration_chain_walk.py"
_DEFAULT_CACHE_ROOT = BACKEND_ROOT / ".migration-cache"
_LOCK_WAIT_SECONDS = 300


def run_alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the real alembic CLI against ``db_path`` (same behavior as before)."""
    env = os.environ.copy()
    env["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{db_path}"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _chain_key() -> str:
    """Content hash of the migration set: env.py + every version script."""
    digest = hashlib.sha256()
    alembic_dir = BACKEND_ROOT / "alembic"
    for path in sorted(alembic_dir.glob("versions/*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    env_py = alembic_dir / "env.py"
    digest.update(env_py.name.encode())
    digest.update(env_py.read_bytes())
    return digest.hexdigest()[:16]


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_is_stale(lock: Path) -> bool:
    try:
        pid = int(lock.read_text().strip() or 0)
    except (FileNotFoundError, ValueError):
        return False
    if _pid_alive(pid):
        return False
    try:
        return time.time() - lock.stat().st_mtime > 10
    except FileNotFoundError:
        return False


class MigrationDbCache:
    """Walk the migration chain once; copy snapshots per test."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        try:
            root = Path(cache_dir) if cache_dir else _DEFAULT_CACHE_ROOT
            root.mkdir(parents=True, exist_ok=True)
            self._cache_root = root
        except OSError:
            self._cache_root = Path(tempfile.mkdtemp(prefix="migration-cache-"))

    def copy(self, revision: str, dest: Path) -> Path:
        """Copy a cached database at ``revision`` to ``dest`` (building if needed)."""
        shutil.copyfile(self._path_for(revision), dest)
        return dest

    def _path_for(self, revision: str) -> Path:
        key = _chain_key()
        key_dir = self._cache_root / key
        manifest_file = key_dir / "manifest.json"
        if not manifest_file.exists():
            self._build_with_lock(key, key_dir, manifest_file)
        manifest = json.loads(manifest_file.read_text())
        snapshot = manifest.get(revision)
        if snapshot is None:
            raise AssertionError(
                f"no cached snapshot for revision {revision!r}; "
                f"walk produced: {sorted(manifest)}"
            )
        return key_dir / snapshot

    def _build_with_lock(
        self, key: str, key_dir: Path, manifest_file: Path
    ) -> None:
        """Build the snapshots under an exclusive lock; wait if another
        process (e.g. a sibling xdist worker) is already building."""
        lock = self._cache_root / "build.lock"
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        while True:
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
            except FileExistsError:
                if manifest_file.exists():
                    return  # another process finished the walk for this key
                if _lock_is_stale(lock) or time.monotonic() > deadline:
                    lock.unlink(missing_ok=True)
                    continue
                time.sleep(0.2)
                continue
            break
        try:
            if manifest_file.exists():
                return
            self._run_walk(key_dir)
            self._prune_other_keys(key)
        finally:
            lock.unlink(missing_ok=True)

    def _run_walk(self, key_dir: Path) -> None:
        key_dir.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [sys.executable, str(_WALK_SCRIPT), str(key_dir)],
            cwd=BACKEND_ROOT,
            env={**os.environ, "RDTOOLS_DOTENV_DISABLED": "1"},
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0 or not (key_dir / "manifest.json").exists():
            shutil.rmtree(key_dir, ignore_errors=True)
            raise AssertionError(
                "migration chain walk failed: "
                f"{result.stderr or result.stdout}"
            )

    def _prune_other_keys(self, current_key: str) -> None:
        """Drop snapshots of earlier migration sets (the cache is disposable)."""
        for entry in self._cache_root.iterdir():
            if (
                entry.is_dir()
                and len(entry.name) == 16
                and entry.name != current_key
                and all(c in "0123456789abcdef" for c in entry.name)
            ):
                shutil.rmtree(entry, ignore_errors=True)
