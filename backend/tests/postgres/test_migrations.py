"""Clean-database migration check against real PostgreSQL (A26).

Runs the actual Alembic migration chain on the throwaway test database and
verifies it upgrades to the single head and is idempotent — the same gate
CI applies to SQLite, here applied to the production engine.
"""

import os
import subprocess
import sys

import pytest
from sqlalchemy import text


def _alembic_env(pg_url: str) -> dict[str, str]:
    env = dict(os.environ)
    env["RDTOOLS_DATABASE__URL"] = pg_url
    return env


def _run_alembic(args: list[str], pg_url: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        env=_alembic_env(pg_url),
        capture_output=True,
        text=True,
        timeout=300,
    )


def test_empty_database_upgrades_to_single_head(pg_engine_empty):
    url = _url_from_env()
    result = _run_alembic(["upgrade", "head"], url)
    assert result.returncode == 0, result.stderr or result.stdout
    checked = _run_alembic(["check"], url)
    assert checked.returncode == 0, checked.stderr or checked.stdout


def test_upgrade_is_idempotent_and_single_head(pg_engine_empty):
    url = _url_from_env()
    first = _run_alembic(["upgrade", "head"], url)
    assert first.returncode == 0, first.stderr or first.stdout
    second = _run_alembic(["upgrade", "head"], url)
    assert second.returncode == 0, second.stderr or second.stdout
    assert "Running upgrade" not in second.stdout

    heads = _run_alembic(["heads"], url)
    assert heads.returncode == 0
    assert len(heads.stdout.strip().splitlines()) == 1


def test_current_revision_matches_head(pg_engine_empty):
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine

    url = _url_from_env()
    upgraded = _run_alembic(["upgrade", "head"], url)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout

    async def read_version():
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                row = await conn.execute(
                    text("SELECT version_num FROM alembic_version")
                )
                return row.scalars().all()
        finally:
            await engine.dispose()

    heads = _run_alembic(["heads"], url)
    expected = heads.stdout.strip().split()[0]
    assert asyncio.run(read_version()) == [expected]


def _url_from_env() -> str:
    url = os.environ.get("RDTOOLS_TEST_POSTGRES_URL", "").strip()
    if not url:
        pytest.skip("RDTOOLS_TEST_POSTGRES_URL is not set")
    return url
