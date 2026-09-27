"""PostgreSQL checks for source authorization before context retrieval."""

import pytest
from sqlalchemy import event

from app.ai.context_bundle import build_task_context_bundle
from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.project import Project
from app.models.repository import Repository
from app.models.team import MemberRole, ProjectMember
from app.models.test_run import TestRun as RunRecord
from app.models.user import User
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal


@pytest.mark.asyncio
@pytest.mark.ai_native_i05
async def test_context_sources_are_filtered_before_postgres_queries(pg_session):
    owner = User(username="i05-owner", email="i05-owner@example.test")
    db = pg_session
    db.add(owner)
    await db.flush()
    project = Project(name="I05 source auth", key="I05SRC", owner_id=owner.id)
    db.add(project)
    await db.flush()

    repository = Repository(
        project_id=project.id,
        name="private repository",
        url="https://example.test/private.git",
        default_branch="restricted",
    )
    space = WikiSpace(project_id=project.id, name="private docs")
    db.add_all([repository, space])
    await db.flush()
    db.add_all([
        WikiPage(
            space_id=space.id, title="private wiki", content="wiki secret",
            author_id=owner.id,
        ),
    ])
    item = WorkItem(
        title="authorized item",
        project_id=project.id,
        reporter_id=owner.id,
        owner_id=owner.id,
        target_repository_id=repository.id,
    )
    db.add(item)
    await db.flush()
    db.add(RunRecord(
        project_id=project.id, work_item_id=item.id,
        name="private test run", status="failed",
    ))

    resources = (
        (PermissionResource.projects, "wiki_page", "wiki_pages"),
        (PermissionResource.repositories, "repository", "repositories"),
        (PermissionResource.testing, "test_run", "test_runs"),
    )
    members: dict[PermissionResource, User] = {}
    for index, (resource, _kind, _table) in enumerate(resources):
        member = User(
            username=f"i05-member-{index}",
            email=f"i05-member-{index}@example.test",
        )
        db.add(member)
        await db.flush()
        db.add_all([
            ProjectMember(
                project_id=project.id,
                user_id=member.id,
                role=MemberRole.member.value,
            ),
            RolePermission(
                project_id=project.id,
                role=MemberRole.member.value,
                resource=resource.value,
                action=PermissionAction.view.value,
                allowed=False,
            ),
        ])
        members[resource] = member
    await db.flush()

    statements: list[str] = []
    bind = db.sync_session.bind

    def record_statement(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement.lower())

    event.listen(bind, "before_cursor_execute", record_statement)
    try:
        for resource, kind, table in resources:
            statements.clear()
            bundle = await build_task_context_bundle(
                db, WorkItemPrincipal(members[resource]), item,
            )
            assert not any(entry["kind"] == kind for entry in bundle["entries"])
            assert not any(f"from {table}" in statement for statement in statements)
    finally:
        event.remove(bind, "before_cursor_execute", record_statement)
