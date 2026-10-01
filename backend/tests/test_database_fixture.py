"""Guard fast schema setup without weakening per-test database isolation."""

import pytest
from sqlalchemy import func, select, text

from app.core.database import Base
from app.models.user import User


@pytest.fixture(scope="module", autouse=True)
def schema_builds():
    builds = {"count": 0}
    original = Base.metadata.create_all

    def counted(*args, **kwargs):
        builds["count"] += 1
        return original(*args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Base.metadata, "create_all", counted)
        yield builds


@pytest.mark.parametrize("request_number", [1, 2, 3])
@pytest.mark.asyncio
async def test_schema_is_reused_but_committed_records_are_isolated(
    db_session, schema_builds, request_number
):
    assert schema_builds["count"] <= 1, "the full schema is rebuilt per test"
    assert await db_session.scalar(select(func.count()).select_from(User)) == 0
    tables = set(
        (await db_session.execute(text("SELECT name FROM sqlite_master WHERE type='table'")))
        .scalars()
        .all()
    )
    assert set(Base.metadata.tables) <= tables
    assert "fixture_ephemeral" not in tables
    databases = (await db_session.execute(text("PRAGMA database_list"))).all()
    assert databases[0][2] == "", "each test must still use an in-memory database"

    # Committing must not contaminate either the template or the next test.
    db_session.add(User(username="fixture-isolation", email="fixture@example.test"))
    await db_session.execute(text("CREATE TABLE fixture_ephemeral (id INTEGER)"))
    await db_session.commit()
    assert await db_session.scalar(select(func.count()).select_from(User)) == 1
