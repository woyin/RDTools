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


@pytest.mark.ai_native_publication
@pytest.mark.ai_native_ci
@pytest.mark.ai_native_usage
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


def test_ai_draft_receipts_are_backfilled_from_the_legacy_table(pg_engine_empty):
    """Preserve SQLite-era generic receipts while splitting the FK target."""
    import asyncio
    import uuid

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.ai_draft import AIDraft, AIDraftKind
    from app.models.draft_adoption import DraftAdoption
    from app.models.test_case_draft import TestCaseDraft
    from app.models.user import User

    url = _url_from_env()
    prior_head = _run_alembic(["upgrade", "82912096c108"], url)
    assert prior_head.returncode == 0, prior_head.stderr or prior_head.stdout
    draft_id = uuid.uuid4()
    receipt_id = uuid.uuid4()

    async def seed_legacy_receipt():
        engine = create_async_engine(url)
        try:
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as db:
                user = User(
                    username=f"migration-{uuid.uuid4().hex[:8]}",
                    email=f"migration-{uuid.uuid4().hex[:8]}@example.test",
                )
                db.add(user)
                await db.flush()
                # JR-M01: Project gained next_work_item_number, so the ORM
                # model no longer matches the parent-revision schema; seed
                # the project with the parent-era columns via raw SQL (same
                # minimal shape the SQLite migration tests use).
                project_id = uuid.uuid4()
                await db.execute(
                    text(
                        "INSERT INTO projects (id, name, key, status, owner_id) "
                        "VALUES (:id, :name, :key, 'active', :owner_id)"
                    ),
                    {
                        "id": project_id,
                        "name": f"Migration {uuid.uuid4().hex[:6]}",
                        "key": f"M{uuid.uuid4().hex[:7].upper()}",
                        "owner_id": user.id,
                    },
                )
                db.add_all([
                    AIDraft(
                        id=draft_id,
                        project_id=project_id,
                        kind=AIDraftKind.intake.value,
                        created_by=user.id,
                        payload={"title": "legacy generic receipt"},
                    ),
                    # The legacy FK points here, even though the same UUID
                    # also belongs to the AIDraft being decided.
                    TestCaseDraft(
                        id=draft_id,
                        project_id=project_id,
                        suggested_by=user.id,
                        test_type="functional",
                        payload={"test_cases": []},
                    ),
                ])
                # Flush both possible FK targets before the legacy receipt.
                await db.flush()
                db.add(
                    DraftAdoption(
                        id=receipt_id,
                        draft_id=draft_id,
                        operation_id="legacy-ai-draft-operation",
                        request_hash="a" * 64,
                        decision=True,
                        decided_by=user.id,
                        created_case_ids=["legacy-work-item-id"],
                    )
                )
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(seed_legacy_receipt())
    upgraded = _run_alembic(["upgrade", "head"], url)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout

    async def read_backfilled_receipt():
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                row = await conn.execute(
                    text("""
                        SELECT id, request_hash, created_case_ids
                        FROM ai_draft_adoptions WHERE draft_id = :draft_id
                    """),
                    {"draft_id": draft_id},
                )
                return row.one()
        finally:
            await engine.dispose()

    migrated_id, request_hash, created_ids = asyncio.run(read_backfilled_receipt())
    assert migrated_id == receipt_id
    assert request_hash == "a" * 64
    assert created_ids == ["legacy-work-item-id"]


def _url_from_env() -> str:
    url = os.environ.get("RDTOOLS_TEST_POSTGRES_URL", "").strip()
    if not url:
        pytest.skip("RDTOOLS_TEST_POSTGRES_URL is not set")
    return url
