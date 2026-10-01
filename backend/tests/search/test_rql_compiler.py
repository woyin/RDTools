"""JR-U05: RQL compiler tests — literal values, enforced visibility, dialect behavior."""

import uuid
from datetime import date, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.component import Component, WorkItemComponent
from app.models.label import Label
from app.models.team import ProjectMember
from app.models.sprint import Sprint, SprintItem
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.workflow_status import WorkflowStatus
from app.search.rql import RqlError, compile_rql, parse


async def add_item(
    db,
    project,
    title,
    *,
    number=None,
    reporter_id=None,
    owner_id=None,
    type="task",
    status="needs_triage",
    priority="medium",
    **extra,
):
    item = WorkItem(
        title=title,
        project_id=project.id,
        number=number,
        reporter_id=reporter_id,
        owner_id=owner_id,
        type=type,
        status=status,
        priority=priority,
        **extra,
    )
    db.add(item)
    await db.flush()
    return item


def canonical(item, project_key):
    return f"{project_key}-{item.number}"


async def run_query(db, user, rql):
    stmt = compile_rql(parse(rql), user)
    return (await db.execute(stmt)).scalars().all()


@pytest_asyncio.fixture
async def dataset(db_session, seed_user, seed_project):
    """A small but complete dataset: labels, component, sprint, epic/parent."""
    seed_project.key = "RPQ"
    other = User(username="alice-rql", email="alice-rql@example.test")
    db_session.add(other)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=other.id))

    login = await add_item(
        db_session,
        seed_project,
        "Login Flow 登录",
        number=1,
        reporter_id=seed_user.id,
        owner_id=other.id,
        type="story",
        status="done",
        priority="high",
        story_points=3,
        resolution="done",
        due_date=date.today() + timedelta(days=5),
        description="User can sign in with email 密码登录",
    )
    logout = await add_item(
        db_session,
        seed_project,
        "LOGOUT page",
        number=2,
        reporter_id=other.id,
        status="in_progress",
        priority="low",
        story_points=8,
    )
    triage = await add_item(
        db_session,
        seed_project,
        "支付流程 bug",
        number=3,
        type="bug",
        status="closed",
        priority="critical",
        parent_id=login.id,
    )
    epic = await add_item(
        db_session,
        seed_project,
        "Auth Epic",
        number=4,
        type="epic",
        status="in_progress",
    )
    epic_child = await add_item(
        db_session,
        seed_project,
        "Epic child",
        number=5,
        parent_id=epic.id,
        status="needs_review",
    )

    for name in ("backend", "frontend"):
        db_session.add(Label(project_id=seed_project.id, name=name, name_lower=name))
    await db_session.flush()
    labels = {
        row.name: row
        for row in (
            await db_session.execute(select(Label).where(Label.project_id == seed_project.id))
        ).scalars()
    }
    await db_session.refresh(login, attribute_names=["labels"])
    await db_session.refresh(logout, attribute_names=["labels"])
    login.labels.append(labels["backend"])
    logout.labels.append(labels["frontend"])

    component = Component(project_id=seed_project.id, name="Auth")
    db_session.add(component)
    await db_session.flush()
    db_session.add(WorkItemComponent(work_item_id=login.id, component_id=component.id))

    sprint = Sprint(project_id=seed_project.id, name="Sprint 1", status="active", goal="g")
    db_session.add(sprint)
    await db_session.flush()
    db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=logout.id))

    await db_session.commit()
    await db_session.refresh(login)
    return {
        "user": seed_user,
        "other": other,
        "project": seed_project,
        "items": [login, logout, triage, epic, epic_child],
        "login": login,
        "logout": logout,
        "triage": triage,
        "epic": epic,
        "epic_child": epic_child,
    }


# --- basic field compilation -------------------------------------------------


@pytest.mark.asyncio
async def test_text_search_is_case_insensitive(db_session, dataset):
    rows = await run_query(db_session, dataset["user"], 'text ~ "LOGIN"')
    titles = {r.title for r in rows}
    assert "Login Flow 登录" in titles
    assert "LOGOUT page" not in titles  # LOGOUT does not contain the substring LOGIN
    assert "支付流程 bug" not in titles

    rows = await run_query(db_session, dataset["user"], 'text ~ "logout PAGE"')
    assert [r.title for r in rows] == ["LOGOUT page"]

    rows = await run_query(db_session, dataset["user"], 'text ~ "密码"')
    assert [r.title for r in rows] == ["Login Flow 登录"]


@pytest.mark.asyncio
async def test_text_negation(db_session, dataset):
    rows = await run_query(db_session, dataset["user"], 'text !~ "登录"')
    assert all("登录" not in r.title for r in rows)
    assert len(rows) == 4


@pytest.mark.asyncio
async def test_status_category_and_enum_fields(db_session, dataset):
    rows = await run_query(db_session, dataset["user"], "statusCategory = done")
    assert {r.title for r in rows} == {"Login Flow 登录", "支付流程 bug"}

    rows = await run_query(db_session, dataset["user"], "statusCategory != todo")
    assert {r.status for r in rows} == {"done", "in_progress", "closed"}

    rows = await run_query(db_session, dataset["user"], "type = bug")
    assert [r.title for r in rows] == ["支付流程 bug"]

    rows = await run_query(db_session, dataset["user"], "priority IN (high, critical)")
    assert {r.priority for r in rows} == {"high", "critical"}

    rows = await run_query(db_session, dataset["user"], "resolution IS NOT EMPTY")
    assert [r.title for r in rows] == ["Login Flow 登录"]


@pytest.mark.asyncio
async def test_custom_status_matches_key_name_and_lifecycle_category(
    db_session, seed_user, seed_project
):
    db_session.add(
        WorkflowStatus(
            project_id=seed_project.id,
            key="awaiting_qa",
            name="等待 QA",
            category="done",
            position=80,
            is_system=False,
            is_active=True,
        )
    )
    item = await add_item(
        db_session,
        seed_project,
        "自定义完成状态事项",
        reporter_id=seed_user.id,
        status="awaiting_qa",
    )
    await db_session.commit()

    assert await run_query(db_session, seed_user, "status = awaiting_qa") == [item]
    assert await run_query(db_session, seed_user, 'status = "等待 QA"') == [item]
    assert await run_query(
        db_session, seed_user, 'status IN ("等待 QA", awaiting_qa)'
    ) == [item]
    assert await run_query(db_session, seed_user, "statusCategory = done") == [item]


@pytest.mark.asyncio
async def test_labels_and_components(db_session, dataset):
    rows = await run_query(db_session, dataset["user"], "labels = backend")
    assert [r.title for r in rows] == ["Login Flow 登录"]

    rows = await run_query(db_session, dataset["user"], "labels IN (backend, frontend)")
    assert {r.title for r in rows} == {"Login Flow 登录", "LOGOUT page"}

    rows = await run_query(db_session, dataset["user"], "labels IS EMPTY")
    assert len(rows) == 3

    rows = await run_query(db_session, dataset["user"], "component = Auth")
    assert [r.title for r in rows] == ["Login Flow 登录"]

    rows = await run_query(db_session, dataset["user"], "component IS EMPTY")
    assert len(rows) == 4


@pytest.mark.asyncio
async def test_numbers_dates_and_users(db_session, dataset):
    rows = await run_query(db_session, dataset["user"], "storyPoints >= 3 AND storyPoints <= 8")
    assert {r.story_points for r in rows} == {3.0, 8.0}

    rows = await run_query(db_session, dataset["user"], "storyPoints IS EMPTY")
    assert len(rows) == 3

    rows = await run_query(db_session, dataset["user"], "due <= startOfDay(7d)")
    assert [r.title for r in rows] == ["Login Flow 登录"]

    rows = await run_query(db_session, dataset["user"], "created >= startOfDay(-1d)")
    assert len(rows) == 5

    rows = await run_query(db_session, dataset["user"], "assignee = currentUser()")
    assert rows == []

    rows = await run_query(db_session, dataset["other"], "assignee = currentUser()")
    assert {r.title for r in rows} == {"Login Flow 登录"}

    rows = await run_query(db_session, dataset["user"], "assignee IS EMPTY")
    assert len(rows) == 4


@pytest.mark.asyncio
async def test_key_parent_epic_sprint_project(db_session, dataset):
    key = dataset["project"].key
    rows = await run_query(db_session, dataset["user"], f'key = "{key}-1"')
    assert [r.title for r in rows] == ["Login Flow 登录"]

    rows = await run_query(db_session, dataset["user"], f'key IN ("{key}-2", "{key}-3")')
    assert {r.title for r in rows} == {"LOGOUT page", "支付流程 bug"}

    rows = await run_query(db_session, dataset["user"], f'parent = "{key}-1"')
    assert [r.title for r in rows] == ["支付流程 bug"]

    rows = await run_query(db_session, dataset["user"], 'epic = "missing"')
    assert rows == []
    rows = await run_query(db_session, dataset["user"], f'epic = "{key}-4"')
    assert [r.title for r in rows] == ["Epic child"]
    rows = await run_query(db_session, dataset["user"], "epic IS EMPTY")
    assert len(rows) == 4

    rows = await run_query(db_session, dataset["user"], "sprint IN openSprints()")
    assert [r.title for r in rows] == ["LOGOUT page"]
    rows = await run_query(db_session, dataset["user"], "sprint IS EMPTY")
    assert len(rows) == 4

    rows = await run_query(db_session, dataset["user"], f"project = {key}")
    assert len(rows) == 5
    rows = await run_query(db_session, dataset["user"], "project = NOPE")
    assert rows == []


@pytest.mark.asyncio
async def test_boolean_combinations_and_order(db_session, dataset):
    rows = await run_query(
        db_session,
        dataset["user"],
        "statusCategory = done OR labels = frontend AND type = story",
    )
    assert {r.title for r in rows} == {"Login Flow 登录", "支付流程 bug"}

    rows = await run_query(
        db_session,
        dataset["user"],
        "NOT (type = bug OR status = done)",
    )
    assert {r.title for r in rows} == {"LOGOUT page", "Auth Epic", "Epic child"}

    rows = await run_query(
        db_session,
        dataset["user"],
        "storyPoints IS NOT EMPTY ORDER BY storyPoints DESC",
    )
    assert [r.story_points for r in rows] == [8.0, 3.0]

    rows = await run_query(
        db_session,
        dataset["user"],
        "storyPoints IS NOT EMPTY OR storyPoints IS EMPTY ORDER BY priority ASC, created DESC",
    )
    assert [r.priority for r in rows] == ["critical", "high", "low", "medium", "medium"]


# --- injection attempts are literal ------------------------------------------


@pytest.mark.asyncio
async def test_injection_attempts_stay_literal(db_session, dataset):
    before = (
        await db_session.execute(select(func.count()).select_from(WorkItem))
    ).scalar()

    payloads = [
        "'; DROP TABLE work_items; --",
        '" OR "1"="1',
        "x%'; DELETE FROM work_items; --",
        "done) OR (1=1",
        "SELECT * FROM users",
        '"\\", UNION SELECT password FROM users --',
    ]
    for payload in payloads:
        for rql in (f'text ~ "{payload}"', f'status = "{payload}"'):
            try:
                rows = await run_query(db_session, dataset["user"], rql)
            except RqlError:
                # Malformed grammar after quote injection is rejected outright.
                continue
            assert rows == [], rql

    after = (
        await db_session.execute(select(func.count()).select_from(WorkItem))
    ).scalar()
    assert after == before == 5

    # A title that literally contains SQL-looking text matches literally.
    tricky = await add_item(
        db_session,
        dataset["project"],
        "fix '; drop table -- bug",
        number=9,
    )
    await db_session.commit()
    rows = await run_query(db_session, dataset["user"], 'text ~ "\'; drop table --"')
    assert [r.title for r in rows] == [tricky.title]


# --- visibility is enforced against OR / NOT escapes --------------------------


@pytest.mark.asyncio
async def test_permission_leak_blocked_for_all_query_shapes(
    db_session, seed_project, seed_user, dataset
):
    outsider = User(username="outsider-rql", email="outsider-rql@example.test")
    db_session.add(outsider)
    await db_session.commit()

    queries = [
        'text ~ "登录"',
        "status = done OR type = bug",
        "NOT type = bug",
        "assignee IS EMPTY OR reporter IS NOT EMPTY",
        "storyPoints >= 0 OR storyPoints < 0",
        "labels IS EMPTY OR labels IS NOT EMPTY",
        "project != DEFINITELY_NOT_MINE",
        "project != DEFINITELY_NOT_MINE AND project != NOT_EXISTENT",
        "sprint IS EMPTY OR sprint IS NOT EMPTY",
    ]
    for rql in queries:
        insider_rows = await run_query(db_session, seed_user, rql)
        assert insider_rows, rql
        outsider_rows = await run_query(db_session, outsider, rql)
        assert outsider_rows == [], rql

    # A project the outsider cannot see is also invisible via key/parent.
    for rql in ['key = "RPQ-1"', 'parent = "RPQ-1"', 'epic = "RPQ-4"']:
        assert await run_query(db_session, outsider, rql) == [], rql


@pytest.mark.asyncio
async def test_search_api_enforces_visibility(db_session, seed_user, seed_project, dataset):
    from app.main import app

    outsider = User(username="api-outsider", email="api-outsider@example.test")
    db_session.add(outsider)
    await db_session.commit()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    try:
        for user, expected_total in ((seed_user, 1), (outsider, 0)):

            async def override_user(user=user):
                return user

            app.dependency_overrides[get_current_user] = override_user
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(
                    "/api/v1/search/work-items",
                    json={"rql": 'text ~ "登录" OR status = done', "page": 1, "page_size": 10},
                )
                assert response.status_code == 200
                body = response.json()
                assert body["total"] == expected_total
                if expected_total == 0:
                    assert body["items"] == []
                else:
                    assert body["items"][0]["key"] == f"{seed_project.key}-1"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_search_api_error_and_suggest(app_client):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/search/work-items",
            json={"rql": "bogus = 1"},
        )
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert detail["message"] == "未知字段 bogus"
        assert detail["position"] == 0

        response = await client.get("/api/v1/search/rql/suggest?q=sta")
        assert response.status_code == 200
        assert response.json()["suggestions"] == ["status", "statusCategory"]

        response = await client.get("/api/v1/search/rql/suggest?field=status")
        assert response.status_code == 200
        assert "done" in response.json()["suggestions"]


# --- compiler-level operator errors ------------------------------------------


def _compile_error(rql: str) -> RqlError:
    with pytest.raises(RqlError) as exc:
        compile_rql(parse(rql), User(id=uuid.uuid4(), username="u", email="u@e.test"))
    return exc.value


@pytest.mark.parametrize(
    "rql",
    [
        "storyPoints ~ 3",
        'text = "x"',
        "key IS EMPTY",
        "text > \"a\"",
        "statusCategory = nonsense",
        "assignee = foo()",
        "created >= startOfDay(zzz)",
        "created >= startOfDay(-7x)",
        "storyPoints = abc",
        'created > "not-a-date"',
        "labels = currentUser()",
        "storyPoints >= now()",
    ],
)
def test_unsupported_combinations_raise_with_position(rql):
    error = _compile_error(rql)
    assert error.position >= 0
    assert error.message


@pytest.mark.asyncio
async def test_key_sort_uses_project_key_then_numeric_sequence(db_session, seed_project, seed_user):
    ten = await add_item(db_session, seed_project, 'Ten', number=10)
    two = await add_item(db_session, seed_project, 'Two', number=2)
    one = await add_item(db_session, seed_project, 'One', number=1)
    stmt = compile_rql(parse('type = task ORDER BY key ASC'), seed_user)
    assert [item.id for item in (await db_session.scalars(stmt)).all()] == [one.id, two.id, ten.id]
    descending = compile_rql(parse('type = task ORDER BY key DESC'), seed_user)
    assert [item.id for item in (await db_session.scalars(descending)).all()] == [ten.id, two.id, one.id]
