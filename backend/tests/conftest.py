"""Shared test fixtures."""

import os
import uuid
from collections.abc import AsyncGenerator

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
    yield

import app.models  # noqa: F401
from app.core.database import Base
from app.core.database import get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.project import Project
from app.models.user import User

@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        yield session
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
