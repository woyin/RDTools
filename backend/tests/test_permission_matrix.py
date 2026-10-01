"""JR-Q01: API access checks across project membership roles.

The core matrix exercises the public work-item, sprint, plan, report, time,
comment, attachment, dependency and event interfaces through the FastAPI app.
It includes both forbidden reads and filtered RQL/export reads so a denied
project cannot leak rows through a global-looking endpoint.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.core.deps import get_current_user
from app.events.service import event_service
from app.models.attachment import Attachment
from app.models.comment import Comment
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.team import MemberRole, ProjectMember
from app.models.time_log import TimeLog
from app.models.user import User, UserRole
from app.models.work_item import WorkItem, WorkItemLink, WorkItemStatus, WorkItemType
from app.work_items.ranking import backfill_rank_at


RoleActors = dict[str, User]


async def _client(app_instance) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance),
        base_url="http://testserver",
    )


async def _role_actors(db_session, seed_project, owner: User) -> RoleActors:
    suffix = uuid.uuid4().hex[:8]
    actors = {
        "owner": owner,
        "outsider": User(
            username=f"outsider-{suffix}", email=f"outsider-{suffix}@example.test"
        ),
        "viewer": User(
            username=f"viewer-{suffix}", email=f"viewer-{suffix}@example.test"
        ),
        "member": User(
            username=f"member-{suffix}", email=f"member-{suffix}@example.test"
        ),
        "project_admin": User(
            username=f"project-admin-{suffix}",
            email=f"project-admin-{suffix}@example.test",
        ),
        "global_admin": User(
            username=f"global-admin-{suffix}",
            email=f"global-admin-{suffix}@example.test",
            role=UserRole.admin.value,
        ),
    }
    db_session.add_all(
        actor for role, actor in actors.items() if role != "owner"
    )
    await db_session.flush()
    db_session.add_all(
        [
            ProjectMember(
                project_id=seed_project.id,
                user_id=actors["viewer"].id,
                role=MemberRole.viewer.value,
            ),
            ProjectMember(
                project_id=seed_project.id,
                user_id=actors["member"].id,
                role=MemberRole.member.value,
            ),
            ProjectMember(
                project_id=seed_project.id,
                user_id=actors["project_admin"].id,
                role=MemberRole.admin.value,
            ),
        ]
    )
    await db_session.flush()
    return actors


def _select_actor(app_instance, actor: User) -> None:
    app_instance.dependency_overrides[get_current_user] = lambda actor=actor: actor


@pytest.mark.asyncio
async def test_core_read_interfaces_follow_role_matrix(
    db_session,
    app_client,
    seed_project,
    seed_user,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    actors = await _role_actors(db_session, seed_project, seed_user)
    item = WorkItem(
        project_id=seed_project.id,
        number=1,
        rank=backfill_rank_at(0),
        title="Visible matrix item",
        type=WorkItemType.task.value,
        status=WorkItemStatus.needs_triage.value,
        reporter_id=seed_user.id,
        owner_id=seed_user.id,
    )
    anchor = WorkItem(
        project_id=seed_project.id,
        number=2,
        rank=backfill_rank_at(1),
        title="Same-project dependency",
        type=WorkItemType.task.value,
        status=WorkItemStatus.needs_triage.value,
        reporter_id=seed_user.id,
    )
    db_session.add_all([item, anchor])
    await db_session.flush()
    seed_project.next_work_item_number = 3

    sprint = Sprint(
        project_id=seed_project.id,
        name="Matrix sprint",
        status=SprintStatus.planning.value,
    )
    db_session.add(sprint)
    await db_session.flush()
    stored_file = tmp_path / "matrix.txt"
    stored_file.write_text("matrix attachment", encoding="utf-8")
    attachment = Attachment(
        entity_type="work_item",
        entity_id=item.id,
        uploaded_by=seed_user.id,
        filename="matrix.txt",
        content_type="text/plain",
        file_size=17,
        storage_path=str(stored_file),
    )
    db_session.add_all(
        [
            SprintItem(sprint_id=sprint.id, work_item_id=item.id),
            TimeLog(
                work_item_id=item.id,
                user_id=seed_user.id,
                hours=1.5,
                logged_date=date(2026, 10, 1),
            ),
            Comment(
                entity_type="work_item",
                entity_id=item.id,
                author_id=seed_user.id,
                content="Existing project comment",
            ),
            attachment,
            WorkItemLink(
                source_id=item.id,
                target_id=anchor.id,
                link_type="relates_to",
            ),
        ]
    )

    private_owner = actors["outsider"]
    private_project = Project(
        name="Private target project",
        key=f"PX{uuid.uuid4().hex[:8].upper()}",
        owner_id=private_owner.id,
    )
    db_session.add(private_project)
    await db_session.flush()
    private_target = WorkItem(
        project_id=private_project.id,
        number=1,
        title="Private linked item must not leak",
        reporter_id=private_owner.id,
    )
    db_session.add(private_target)
    await db_session.flush()
    db_session.add(
        WorkItemLink(
            source_id=item.id,
            target_id=private_target.id,
            link_type="relates_to",
        )
    )
    seed_project.next_work_item_number = 3
    await db_session.flush()
    # The request session must load selectin relationships just like a fresh
    # production request session; keep fixture ORM objects out of its identity map.
    db_session.expunge_all()

    async def no_recent_events(_db, _project_id: str, *, limit: int = 50):
        return []

    async def one_keepalive(_project_id: str, after_cursor: str | None = None):
        yield None

    monkeypatch.setattr(event_service, "get_recent_events", no_recent_events)
    monkeypatch.setattr(event_service, "subscribe_project_events", one_keepalive)
    project_id = str(seed_project.id)
    item_id = str(item.id)
    item_key = f"{seed_project.key}-{item.number}"
    routes: list[tuple[str, Callable[[httpx.AsyncClient], object]]] = []

    async def read(path: str):
        async def request(client: httpx.AsyncClient):
            return await client.get(path)

        return request

    async def rql(client: httpx.AsyncClient):
        return await client.post(
            "/api/v1/search/work-items",
            json={"rql": f"project = {seed_project.key}", "page": 1, "page_size": 25},
        )

    async def export(client: httpx.AsyncClient):
        return await client.post(
            "/api/v1/search/work-items/export",
            json={"rql": f"project = {seed_project.key}"},
        )

    routes.extend(
        [
            ("project detail", await read(f"/api/v1/projects/{project_id}")),
            ("project milestones", await read(f"/api/v1/projects/{project_id}/milestones")),
            ("project overview", await read(f"/api/v1/projects/{project_id}/overview")),
            ("work-item detail", await read(f"/api/v1/work-items/{item_id}")),
            ("work-item key lookup", await read(f"/api/v1/work-items/by-key/{item_key}")),
            ("project work-item list", await read(f"/api/v1/work-items/?project_id={project_id}")),
            ("board", await read(f"/api/v1/work-items/board?project={seed_project.key}")),
            ("sprint list", await read(f"/api/v1/sprints/?project_id={project_id}")),
            ("sprint detail", await read(f"/api/v1/sprints/{sprint.id}")),
            ("sprint board", await read(f"/api/v1/sprints/{sprint.id}/board")),
            ("sprint item list", await read(f"/api/v1/sprints/{sprint.id}/items")),
            (
                "sprint capacities",
                await read(f"/api/v1/sprints/projects/{project_id}/capacities"),
            ),
            (
                "sprint burndown report",
                await read(f"/api/v1/sprints/{sprint.id}/burndown"),
            ),
            (
                "sprint burnup report",
                await read(f"/api/v1/sprints/{sprint.id}/burnup"),
            ),
            (
                "sprint flow report",
                await read(f"/api/v1/sprints/{sprint.id}/cumulative-flow"),
            ),
            (
                "project velocity report",
                await read(f"/api/v1/sprints/projects/{project_id}/velocity"),
            ),
            ("project timeline", await read(f"/api/v1/projects/{project_id}/timeline")),
            (
                "people workload",
                await read(
                    f"/api/v1/projects/{project_id}/workload?date_from=2026-10-01&date_to=2026-10-01"
                ),
            ),
            (
                "management report",
                await read(
                    f"/api/v1/reports/projects/{project_id}/management?date_from=2026-10-01&date_to=2026-10-01"
                ),
            ),
            (
                "management report export",
                await read(
                    f"/api/v1/reports/projects/{project_id}/management.csv?date_from=2026-10-01&date_to=2026-10-01"
                ),
            ),
            (
                "time log list",
                await read(f"/api/v1/time-logs/?work_item_id={item_id}"),
            ),
            ("time summary", await read(f"/api/v1/time-logs/summary?work_item_id={item_id}")),
            ("dependency links", await read(f"/api/v1/work-items/{item_id}/links")),
            (
                "comments",
                await read(f"/api/v1/comments/?entity_type=work_item&entity_id={item_id}"),
            ),
            (
                "attachments",
                await read(f"/api/v1/attachments/?entity_type=work_item&entity_id={item_id}"),
            ),
            (
                "attachment download",
                await read(f"/api/v1/attachments/{attachment.id}/download"),
            ),
            (
                "Gantt timeline",
                await read(f"/api/v1/gantt/projects/{project_id}/timeline"),
            ),
            (
                "recent project events",
                await read(f"/api/v1/events/projects/{project_id}/recent"),
            ),
            (
                "project event stream",
                await read(f"/api/v1/events/projects/{project_id}/stream"),
            ),
            (
                "project keyword search",
                await read(
                    f"/api/v1/search/?q=matrix&project_id={project_id}&limit=10"
                ),
            ),
            ("visibility-scoped RQL", rql),
            ("visibility-scoped RQL export", export),
        ]
    )

    async with await _client(app_client) as client:
        for role, actor in actors.items():
            _select_actor(app_client, actor)
            for interface, request in routes:
                response = await request(client)  # type: ignore[operator]
                if role == "outsider" and interface not in {
                    "visibility-scoped RQL",
                    "visibility-scoped RQL export",
                }:
                    assert response.status_code == 403, f"{role} unexpectedly read {interface}: {response.text}"
                else:
                    assert response.status_code == 200, f"{role} could not read {interface}: {response.text}"
                if role == "outsider" and interface == "visibility-scoped RQL":
                    assert response.json()["items"] == []
                if role == "outsider" and interface == "visibility-scoped RQL export":
                    assert item_key not in response.text

            if role not in {"outsider", "global_admin"}:
                links = await client.get(f"/api/v1/work-items/{item_id}/links")
                assert links.status_code == 200
                assert all(
                    link["target_id"] != str(private_target.id)
                    for link in links.json()
                ), f"{role} saw a cross-project link target"


@pytest.mark.asyncio
async def test_core_write_interfaces_require_edit_roles(
    db_session,
    app_client,
    seed_project,
    seed_user,
    monkeypatch: pytest.MonkeyPatch,
):
    actors = await _role_actors(db_session, seed_project, seed_user)
    seed_item = WorkItem(
        project_id=seed_project.id,
        number=1,
        rank=backfill_rank_at(0),
        title="Matrix write target",
        type=WorkItemType.task.value,
        status=WorkItemStatus.needs_triage.value,
        reporter_id=seed_user.id,
    )
    db_session.add(seed_item)
    await db_session.flush()
    seed_project.next_work_item_number = 2

    role_items: dict[str, tuple[WorkItem, WorkItem]] = {}
    for index, (role, actor) in enumerate(actors.items(), start=1):
        source = WorkItem(
            project_id=seed_project.id,
            number=index + 1,
            rank=backfill_rank_at(index),
            title=f"{role} dependency source",
            type=WorkItemType.task.value,
            reporter_id=seed_user.id,
        )
        target = WorkItem(
            project_id=seed_project.id,
            number=index + 1 + len(actors),
            rank=backfill_rank_at(index + len(actors)),
            title=f"{role} dependency target",
            type=WorkItemType.task.value,
            reporter_id=seed_user.id,
        )
        role_items[role] = (source, target)
        db_session.add_all([source, target])
    await db_session.flush()
    seed_project.next_work_item_number = 2 + len(actors) * 2
    role_time_logs = {
        role: TimeLog(
            work_item_id=seed_item.id,
            user_id=actor.id,
            hours=1,
            logged_date=date(2026, 10, 1),
        )
        for role, actor in actors.items()
    }
    db_session.add_all(role_time_logs.values())
    await db_session.flush()
    db_session.expunge_all()

    write_roles = {"owner", "member", "project_admin", "global_admin"}

    async def fake_save_file(_file, _entity_type: str, _entity_id: uuid.UUID):
        return ("/tmp/matrix-upload.txt", 3)

    from app.attachments.service import StorageService

    monkeypatch.setattr(StorageService, "save_file", staticmethod(fake_save_file))
    async with await _client(app_client) as client:
        for role, actor in actors.items():
            _select_actor(app_client, actor)
            allowed = role in write_roles
            create = await client.post(
                "/api/v1/work-items/",
                json={
                    "title": f"Created by {role}",
                    "type": "task",
                    "project_id": str(seed_project.id),
                },
            )
            assert create.status_code == (201 if allowed else 403), f"{role} create: {create.text}"

            milestone = await client.post(
                f"/api/v1/projects/{seed_project.id}/milestones",
                json={"name": f"Matrix milestone {role}"},
            )
            assert milestone.status_code == (201 if allowed else 403), (
                f"{role} milestone create: {milestone.text}"
            )

            update_response = await client.put(
                f"/api/v1/work-items/{seed_item.id}",
                json={"title": f"Edited by {role}"},
            )
            assert update_response.status_code == (200 if allowed else 403), (
                f"{role} edit: {update_response.text}"
            )

            bulk_edit = await client.post(
                "/api/v1/work-items/bulk/edit",
                json={
                    "ids": [str(seed_item.id)],
                    "priority": {
                        "owner": "high",
                        "member": "low",
                        "project_admin": "critical",
                        "global_admin": "medium",
                        "viewer": "high",
                        "outsider": "high",
                    }[role],
                },
            )
            assert bulk_edit.status_code == (200 if allowed else 422), (
                f"{role} bulk edit: {bulk_edit.text}"
            )

            source, target = role_items[role]
            rank_response = await client.post(
                f"/api/v1/work-items/{source.id}/rank",
                json={"after_id": str(target.id)},
            )
            assert rank_response.status_code == (200 if allowed else 403), (
                f"{role} rank: {rank_response.text}"
            )

            time_log = await client.post(
                "/api/v1/time-logs/",
                json={
                    "work_item_id": str(seed_item.id),
                    "hours": 1.0,
                    "logged_date": "2026-10-01",
                },
            )
            assert time_log.status_code == (201 if allowed else 403), (
                f"{role} time log: {time_log.text}"
            )
            time_log_id = role_time_logs[role].id
            edit_log = await client.put(
                f"/api/v1/time-logs/{time_log_id}", json={"hours": 2.0}
            )
            assert edit_log.status_code == (200 if allowed else 403), (
                f"{role} time log edit: {edit_log.text}"
            )
            delete_log = await client.delete(f"/api/v1/time-logs/{time_log_id}")
            assert delete_log.status_code == (204 if allowed else 403), (
                f"{role} time log delete: {delete_log.text}"
            )

            comment = await client.post(
                f"/api/v1/comments/?entity_type=work_item&entity_id={seed_item.id}",
                json={
                    "content": (
                        f"Comment by {role} "
                        f"@[viewer](user:{actors['viewer'].id})"
                    )
                },
            )
            assert comment.status_code == (201 if allowed else 403), (
                f"{role} comment: {comment.text}"
            )
            if allowed:
                comment_id = comment.json()["id"]
                edit_comment = await client.patch(
                    f"/api/v1/comments/{comment_id}",
                    json={"content": f"Edited by {role}"},
                )
                assert edit_comment.status_code == 200, (
                    f"{role} comment edit: {edit_comment.text}"
                )
                delete_comment = await client.delete(
                    f"/api/v1/comments/{comment_id}"
                )
                assert delete_comment.status_code == 204, (
                    f"{role} comment delete: {delete_comment.text}"
                )

            dependency = await client.post(
                f"/api/v1/work-items/{source.id}/links",
                json={"link_type": "relates_to", "target_id": str(target.id)},
            )
            assert dependency.status_code == (201 if allowed else 403), (
                f"{role} dependency: {dependency.text}"
            )

            refinement = await client.post(
                f"/api/v1/work-items/{source.id}/ai/refinement-drafts"
            )
            assert refinement.status_code == (200 if allowed else 403), (
                f"{role} AI refinement draft: {refinement.text}"
            )

            decomposition = await client.post(
                f"/api/v1/work-items/{source.id}/ai/decomposition-drafts",
                json={"mode": "children"},
            )
            assert decomposition.status_code == (200 if allowed else 403), (
                f"{role} AI decomposition draft: {decomposition.text}"
            )

            intake_draft = await client.post(
                "/api/v1/work-items/intake/drafts",
                json={
                    "project_id": str(seed_project.id),
                    "raw_text": f"Requirement draft from {role}",
                },
            )
            assert intake_draft.status_code == (201 if allowed else 403), (
                f"{role} AI intake draft: {intake_draft.text}"
            )

            capacity = await client.put(
                f"/api/v1/sprints/projects/{seed_project.id}/capacities",
                json={
                    "user_id": str(seed_user.id),
                    "capacity_kind": "human",
                    "available_hours_per_day": 6,
                    "capacity_share": 0.5,
                },
            )
            assert capacity.status_code == (200 if allowed else 403), (
                f"{role} capacity: {capacity.text}"
            )

            upload = await client.post(
                "/api/v1/attachments/upload",
                data={"entity_type": "work_item", "entity_id": str(seed_item.id)},
                files={"file": ("matrix-upload.txt", b"abc", "text/plain")},
            )
            assert upload.status_code == (201 if allowed else 403), (
                f"{role} attachment upload: {upload.text}"
            )
