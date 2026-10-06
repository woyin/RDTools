"""Build snapshot databases for every migration revision in one chain walk.

Run as a fresh subprocess (parent: tests/migration_support.py)::

    python tests/_migration_chain_walk.py <cache_dir>

A fresh interpreter is required so ``app.core.config.get_settings()`` reads
the ``RDTOOLS_DATABASE__URL`` we inject here (in the pytest process those
settings are already cached for the test database). The chain is walked
in-process with ``alembic.command.upgrade`` step by step; after every step
the database file is snapshotted, giving every revision its own cached
database without re-running the prefix chain per revision.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    cache_dir = Path(sys.argv[1])
    walk_db = cache_dir / "walk.db"
    os.environ["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{walk_db}"

    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config("alembic.ini")  # cwd must be the backend root
    script = ScriptDirectory.from_config(cfg)
    # Newest-first by default; reverse to walk base -> head.
    order = list(script.walk_revisions("base", "heads"))[::-1]

    manifest: dict[str, str] = {}
    for revision in order:
        command.upgrade(cfg, revision.revision)
        dest = cache_dir / f"at-{revision.revision}.db"
        shutil.copyfile(walk_db, dest)
        manifest[revision.revision] = dest.name

    manifest["head"] = manifest[order[-1].revision]
    tmp = cache_dir / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest))
    os.replace(tmp, cache_dir / "manifest.json")  # atomic: readers never see a half manifest
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
