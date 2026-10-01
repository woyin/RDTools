"""JR-U05: RQL results are identical on SQLite and PostgreSQL.

The compiler must produce semantically equivalent SQLAlchemy expressions on
both dialects — in particular case-insensitive ``text ~`` matching (``ILIKE``
on PostgreSQL vs ``lower(...) LIKE`` on SQLite). This module seeds the *same*
dataset into a real PostgreSQL database and a local in-memory SQLite database
and asserts the same queries return the same items in the same order.
"""


import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models.label import Label
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem
from app.search.rql import compile_rql, parse

# (rql, ordered) — ordered would need a unique, non-nullable sort field; the
# RQL field set has none (priority/storyPoints have ties or NULLs, and PG vs
# SQLite place NULLs differently on ties), so all parity comparisons are
# unordered set comparisons.
PARITY_QUERIES: list[str] = [
    'text ~ "LOGIN"',
    'text ~ "登录"',
    'text !~ "login"',
    'text ~ "Auth Epic"',
    "status = done",
    "statusCategory = done",
    "statusCategory != todo",
    "type = bug",
    "priority IN (high, critical)",
    "storyPoints >= 3 AND storyPoints <= 8",
    "storyPoints IS EMPTY",
    "resolution IS NOT EMPTY",
    "labels = backend",
    "labels IN (backend, frontend)",
    "labels IS EMPTY",
    "component = Auth",
    "component IS EMPTY",
    "assignee IS EMPTY",
    "assignee = alice",
    "reporter = alice",
    "project = RQLP",
    'key = "RQLP-1"',
    'key IN ("RQLP-2", "RQLP-3")',
    'parent = "RQLP-1"',
    'epic = "RQLP-4"',
    "epic IS EMPTY",
    "sprint IN openSprints()",
    "sprint IS EMPTY",
    "due <= startOfDay(7d)",
    "created >= startOfDay(-1d)",
    "status = done OR labels = frontend AND type = story",
    "NOT (type = bug OR status = done)",
]


def _titles(rows):
    return [r.title for r in rows]


async def _seed(session):
    """Seed the shared parity dataset; returns nothing (titles are the join key)."""
    owner = User(username="owner-rql", email="owner-rql@example.test")
    alice = User(username="alice", email="alice-rql@example.test")
    session.add_all([owner, alice])
    await session.flush()

    project = Project(name="RQL Parity", key="RQLP", owner_id=owner.id)
    session.add(project)
    await session.flush()
    session.add(ProjectMember(project_id=project.id, user_id=alice.id))

    from datetime import date, timedelta

    items = {
        "login": WorkItem(
            title="Login Flow 登录",
            project_id=project.id,
            number=1,
            reporter_id=owner.id,
            owner_id=alice.id,
            type="story",
            status="done",
            priority="high",
            story_points=3,
            resolution="done",
            due_date=date.today() + timedelta(days=5),
            description="User can sign in with email 密码登录",
        ),
        "logout": WorkItem(
            title="LOGOUT page",
            project_id=project.id,
            number=2,
            reporter_id=alice.id,
            status="in_progress",
            priority="low",
            story_points=8,
        ),
        "triage": WorkItem(
            title="支付流程 bug",
            project_id=project.id,
            number=3,
            type="bug",
            status="closed",
            priority="critical",
            parent_id=None,
        ),
        "epic": WorkItem(
            title="Auth Epic",
            project_id=project.id,
            number=4,
            type="epic",
            status="in_progress",
        ),
        "child": WorkItem(
            title="Epic child",
            project_id=project.id,
            number=5,
            status="needs_review",
        ),
    }
    session.add_all(items.values())
    await session.flush()

    items["triage"].parent_id = items["login"].id
    items["child"].parent_id = items["epic"].id

    for name in ("backend", "frontend"):
        session.add(Label(project_id=project.id, name=name, name_lower=name))
    await session.flush()
    labels = {
        row.name: row
        for row in (
            await session.execute(select(Label).where(Label.project_id == project.id))
        ).scalars()
    }
    await session.refresh(items["login"], attribute_names=["labels"])
    await session.refresh(items["logout"], attribute_names=["labels"])
    items["login"].labels.append(labels["backend"])
    items["logout"].labels.append(labels["frontend"])

    from app.models.component import Component, WorkItemComponent

    component = Component(project_id=project.id, name="Auth")
    session.add(component)
    await session.flush()
    session.add(WorkItemComponent(work_item_id=items["login"].id, component_id=component.id))

    sprint = Sprint(project_id=project.id, name="Sprint 1", status="active")
    session.add(sprint)
    await session.flush()
    session.add(SprintItem(sprint_id=sprint.id, work_item_id=items["logout"].id))

    await session.commit()


async def _run(session, user, rql):
    stmt = compile_rql(parse(rql), user)
    rows = (await session.execute(stmt)).scalars().all()
    return _titles(rows)


@pytest.mark.asyncio
async def test_rql_results_match_between_sqlite_and_postgres(pg_session_factory):
    pg_factory = pg_session_factory
    sqlite_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with sqlite_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sqlite_factory = async_sessionmaker(sqlite_engine, expire_on_commit=False)

    try:
        async with pg_factory() as pg, sqlite_factory() as lite:
            await _seed(pg)
            await _seed(lite)

            pg_owner = (
                await pg.execute(select(User).where(User.username == "owner-rql"))
            ).scalar_one()
            lite_owner = (
                await lite.execute(select(User).where(User.username == "owner-rql"))
            ).scalar_one()

            for rql in PARITY_QUERIES:
                pg_titles = await _run(pg, pg_owner, rql)
                lite_titles = await _run(lite, lite_owner, rql)
                assert sorted(pg_titles) == sorted(lite_titles), rql
                assert pg_titles, f"parity query matched nothing on either side: {rql}"

            for direction in ("ASC", "DESC"):
                rql = f"project = RQLP ORDER BY key {direction}"
                assert await _run(pg, pg_owner, rql) == await _run(lite, lite_owner, rql)
    finally:
        await sqlite_engine.dispose()
