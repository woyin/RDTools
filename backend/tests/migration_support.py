"""Session-wide cache of alembic-built SQLite databases for migration tests.

Every migration test needs a database already at its parent revision; each
test used to rebuild its own prefix chain from empty (a ~2s alembic run per
test, with ~17 distinct parent revisions per session). This module walks the
real migration chain ONCE per pytest session (empty -> head, snapshotting
every revision state, see tests/_migration_chain_walk.py) and hands every
test its own copy of the snapshot at the revision it asks for, so a test only
executes the migrations between its parent revision and the revision it
actually studies.

``copy`` writes a fresh file per test, so seeding rows or upgrading further
cannot contaminate later tests. At least one full from-empty
upgrade-to-head-plus-check test remains uncached on purpose
(test_actor_foundation_migration).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]

_WALK_SCRIPT = Path(__file__).resolve().parent / "_migration_chain_walk.py"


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


class MigrationDbCache:
    """Walk the migration chain once per session; copy snapshots per test."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir
        self._manifest: dict[str, Path] | None = None

    def copy(self, revision: str, dest: Path) -> Path:
        """Copy a cached database at ``revision`` to ``dest`` (building if needed)."""
        shutil.copyfile(self._path_for(revision), dest)
        return dest

    def _load_manifest(self) -> dict[str, Path]:
        if self._manifest is None:
            manifest_file = self._cache_dir / "manifest.json"
            if not manifest_file.exists():
                result = subprocess.run(
                    [sys.executable, str(_WALK_SCRIPT), str(self._cache_dir)],
                    cwd=BACKEND_ROOT,
                    env={
                        **os.environ,
                        "RDTOOLS_DOTENV_DISABLED": "1",
                    },
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if result.returncode != 0 or not manifest_file.exists():
                    raise AssertionError(
                        "session cache failed to walk the migration chain: "
                        f"{result.stderr or result.stdout}"
                    )
            self._manifest = {
                revision: self._cache_dir / name
                for revision, name in json.loads(
                    manifest_file.read_text()
                ).items()
            }
        return self._manifest

    def _path_for(self, revision: str) -> Path:
        manifest = self._load_manifest()
        snapshot = manifest.get(revision)
        if snapshot is None:
            raise AssertionError(
                f"no cached snapshot for revision {revision!r}; "
                f"walk produced: {sorted(manifest)}"
            )
        return snapshot
