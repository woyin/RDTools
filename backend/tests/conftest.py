"""Shared test fixtures."""

import os
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path

# JR-A01: tests must never read the developer's local .env — test outcomes
# must not depend on local secrets or trigger real provider calls. Must be
# set before any test constructs Settings.
os.environ.setdefault("RDTOOLS_DOTENV_DISABLED", "1")

# JR-A02: test processes run with the E2E stub provider enabled by default so
# router-level AI availability guards stay open; individual tests that need
# the "unconfigured" behavior monkeypatch it back to False. Must run before
# any test hits an /ai/* endpoint.
from app.core.config import get_settings  # noqa: E402

get_settings().ai.stub_responses = True

import pytest
import pytest_asyncio
import aiosqlite
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.fixture(autouse=True)
def _ai_stub_responses_default():
    """Keep the E2E stub enabled even after get_settings.cache_clear().

    Some tests rebuild the cached Settings (which resets stub_responses to
    its False default and would trip the JR-A02 availability guard with 503).
    Tests that need the "unconfigured" behavior monkeypatch it to False
    themselves, which takes precedence because it runs after this fixture.
    """
    get_settings().ai.stub_responses = True
    # Existing fixtures exercise the supported v1 generation/old-draft path.
    # Protocol tests explicitly enable v2; production defaults to v2.
    get_settings().ai.requirement_generation_v2 = False
    yield

import app.models  # noqa: F401
from app.core.database import Base
from app.core.database import get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.project import Project
from app.models.user import User
from tests.migration_support import MigrationDbCache

@pytest.fixture(scope="session")
def migration_db_cache() -> MigrationDbCache:
    """One chain walk (empty -> head, every revision snapshotted), copied per test.

    Migration tests need a database already at their parent revision; the
    identical prefix chain used to rerun from empty in every test. The walk
    runs once per machine per migration set: snapshots live in
    backend/.migration-cache/<content-hash>/ keyed by the hash of the
    alembic env + version scripts, so repeated pytest sessions and parallel
    xdist workers share one build. Every test receives its own file copy so
    per-test writes stay isolated.
    """
    return MigrationDbCache()

@pytest.fixture(scope="session")
def _sqlite_schema_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the empty schema once, without sharing test connections or data."""
    path = tmp_path_factory.mktemp("sqlite-schema") / "template.db"
    engine = create_engine(f"sqlite:///{path}")
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()
    return path


@pytest_asyncio.fixture
async def db_session(_sqlite_schema_template: Path) -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            raw = await conn.get_raw_connection()
            target = raw.driver_connection
            assert isinstance(target, aiosqlite.Connection)
            # The public SQLite backup API copies the schema to this test's
            # own in-memory connection. The template is opened read-only;
            # commits and DDL in a test cannot contaminate later tests.
            async with aiosqlite.connect(
                _sqlite_schema_template.as_uri() + "?mode=ro", uri=True
            ) as source:
                await source.backup(target)
        Session = async_sessionmaker(engine, expire_on_commit=False)
        async with Session() as session:
            yield session
    finally:
        await engine.dispose()

@pytest_asyncio.fixture
async def seed_user(db_session: AsyncSession) -> User:
    user = User(
        username=f"user-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user

@pytest_asyncio.fixture
async def seed_project(db_session: AsyncSession, seed_user: User) -> Project:
    project = Project(
        name="Test Project",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(project)
    await db_session.flush()
    await db_session.refresh(project)
    return project

@pytest_asyncio.fixture
def app_client(db_session: AsyncSession, seed_user: User):
    """Return app with DB and auth overrides; caller manages httpx client."""
    async def override_db():
        yield db_session

    async def override_user():
        return seed_user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    try:
        yield app
    finally:
        app.dependency_overrides.clear()
