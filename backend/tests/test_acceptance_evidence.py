"""Z2-T3: human acceptance evidence (product-design §4.3).

The router runs on a minimal app so the endpoints can be verified before the
route-registration task wires them into ``app/main.py``.
"""

import json
import types
from datetime import datetime

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import invalidate_permission_cache
from app.models.audit_log import AuditLog
from app.models.permission import (
    PermissionAction,
    PermissionResource,
    RolePermission,
)
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserKind, UserRole
from app.models.work_item import WorkItem
from app.models.work_item_evidence import WorkItemAcceptanceEvidence
from app.work_items import acceptance_evidence as evidence_service
from app.work_items.acceptance_evidence_router import router as evidence_router

API_PREFIX = "/api/v1"


@pytest_asyncio.fixture
async def client(db_session, seed_user):
    """Router-only app plus a switchable current user."""
    app = FastAPI()
    app.include_router(evidence_router, prefix=API_PREFIX)
    state = {"user": seed_user}

    async def override_db():
        yield db_session

    def override_user():
        return state["user"]

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http, state
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def item(db_session, seed_user):
    """A project item owned by the acting user (full project permissions)."""
    project = Project(name="验收项目", key="AE", owner_id=seed_user.id)
    db_session.add(project)
    await db_session.flush()
    work_item = WorkItem(
        project_id=project.id,
        number=1,
        title="验收证据事项",
        reporter_id=seed_user.id,
        revision=1,
    )
    db_session.add(work_item)
    await db_session.flush()
    await db_session.refresh(work_item)
    return work_item


def _url(item: WorkItem) -> str:
    return f"{API_PREFIX}/work-items/{item.id}/acceptance-evidence"


async def _add_user(db_session, username: str, **fields) -> User:
    user = User(username=username, email=f"{username}@example.test", **fields)
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


async def _add_member(db_session, project_id, user: User, role: str) -> None:
    db_session.add(ProjectMember(project_id=project_id, user_id=user.id, role=role))
    await db_session.flush()


@pytest.mark.asyncio
class TestAcceptanceEvidence:
    async def test_create_each_kind(self, client, item):
        http, _ = client
        payloads = [
            {"kind": "pull_request", "url": "https://example.test/pull/7", "title": "PR 7"},
            {"kind": "commit", "sha": "abc1234"},
            {
                "kind": "test_result",
                "test_name": "pytest tests/test_acceptance_evidence.py",
                "test_status": "passed",
                "url": "https://ci.example.test/1",
            },
            {"kind": "human_conclusion", "verdict": "pass", "note": "已人工复核"},
        ]
        for body in payloads:
            res = await http.post(_url(item), json={**body, "expected_revision": 1})
            assert res.status_code == 201, res.text
            stored = res.json()
            assert stored["kind"] == body["kind"]
            assert stored["work_item_revision"] == 1
            for field, value in body.items():
                assert stored[field] == value

        listing = (await http.get(_url(item))).json()
        assert [entry["kind"] for entry in listing["items"]] == [
            "pull_request",
            "commit",
            "test_result",
            "human_conclusion",
        ]
        assert listing["summary"]["kinds_present"] == [
            "pull_request",
            "commit",
            "test_result",
            "human_conclusion",
        ]
        assert listing["summary"]["missing_kinds"] == []

    async def test_pr_requires_http_url(self, client, item):
        http, _ = client
        missing = await http.post(_url(item), json={"kind": "pull_request", "expected_revision": 1})
        assert missing.status_code == 422
        not_http = await http.post(
            _url(item),
            json={"kind": "pull_request", "url": "example.test/pull/1", "expected_revision": 1},
        )
        assert not_http.status_code == 422
        assert not_http.json()["detail"] == "链接必须是 http(s) 地址"

    async def test_commit_rejects_uppercase_sha(self, client, item):
        http, _ = client
        res = await http.post(
            _url(item), json={"kind": "commit", "sha": "ABC1234", "expected_revision": 1}
        )
        assert res.status_code == 422
        assert res.json()["detail"] == "提交 SHA 必须是 7-40 位小写十六进制"
        too_short = await http.post(
            _url(item), json={"kind": "commit", "sha": "abc123", "expected_revision": 1}
        )
        assert too_short.status_code == 422

    async def test_field_cross_conflicts_rejected(self, client, item):
        http, _ = client
        # A commit carries no URL and a pull request carries no SHA.
        commit_with_url = await http.post(
            _url(item),
            json={
                "kind": "commit",
                "sha": "abc1234",
                "url": "https://example.test/x",
                "expected_revision": 1,
            },
        )
        assert commit_with_url.status_code == 422
        assert commit_with_url.json()["detail"] == "字段与证据类型不匹配"
        pr_with_sha = await http.post(
            _url(item),
            json={
                "kind": "pull_request",
                "url": "https://example.test/pull/1",
                "sha": "abc1234",
                "expected_revision": 1,
            },
        )
        assert pr_with_sha.status_code == 422
        conclusion_with_url = await http.post(
            _url(item),
            json={
                "kind": "human_conclusion",
                "verdict": "pass",
                "note": "ok",
                "url": "https://example.test/pull/1",
                "expected_revision": 1,
            },
        )
        assert conclusion_with_url.status_code == 422

    async def test_fingerprint_is_idempotent(self, client, db_session, item):
        http, _ = client
        body = {"kind": "commit", "sha": "deadbee", "expected_revision": 1}
        first = await http.post(_url(item), json=body)
        second = await http.post(_url(item), json=body)
        assert first.status_code == 201
        assert second.status_code == 200
        assert second.json()["id"] == first.json()["id"]
        stored = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert stored == 1

    async def test_agent_identity_forbidden(self, client, db_session, item):
        http, state = client
        agent = await _add_user(
            db_session, "agent-runner", user_kind=UserKind.agent.value
        )
        await _add_member(db_session, item.project_id, agent, "owner")
        state["user"] = agent
        res = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 1},
        )
        assert res.status_code == 403
        assert res.json()["detail"] == "自动化身份不能提交人工验收证据"

    async def test_kind_limit_50(self, client, db_session, item):
        http, _ = client
        for index in range(50):
            db_session.add(
                WorkItemAcceptanceEvidence(
                    project_id=item.project_id,
                    work_item_id=item.id,
                    kind="commit",
                    sha=f"abc{index:04d}",
                    fingerprint=f"seed-{index:03d}",
                    work_item_revision=1,
                    created_by=item.reporter_id,
                )
            )
        await db_session.flush()
        res = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abcdef1", "expected_revision": 1},
        )
        assert res.status_code == 422
        assert res.json()["detail"] == "该类验收证据已达上限"

    async def test_delete_by_author(self, client, db_session, item):
        http, _ = client
        created = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 1},
        )
        evidence_id = created.json()["id"]
        row = await db_session.scalar(
            select(WorkItemAcceptanceEvidence).where(
                WorkItemAcceptanceEvidence.id == evidence_id
            )
        )
        fingerprint = row.fingerprint
        res = await http.delete(f"{_url(item)}/{evidence_id}")
        assert res.status_code == 204
        remaining = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert remaining == 0
        audit = await db_session.scalar(
            select(AuditLog).where(
                AuditLog.action == "work_item.acceptance_evidence.remove"
            )
        )
        assert audit is not None
        changes = json.loads(audit.changes)
        assert changes["kind"] == "commit"
        assert changes["evidence_id"] == evidence_id
        assert changes["fingerprint"] == fingerprint

    async def test_delete_by_admin(self, client, db_session, item):
        http, state = client
        created = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 1},
        )
        evidence_id = created.json()["id"]
        # A global admin may remove another human's evidence.
        admin = await _add_user(db_session, "global-admin", role=UserRole.admin.value)
        state["user"] = admin
        res = await http.delete(f"{_url(item)}/{evidence_id}")
        assert res.status_code == 204
        remaining = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert remaining == 0

    async def test_delete_by_other_member_forbidden(self, client, db_session, item):
        http, state = client
        created = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 1},
        )
        evidence_id = created.json()["id"]
        member = await _add_user(db_session, "plain-member")
        await _add_member(db_session, item.project_id, member, "member")
        state["user"] = member
        res = await http.delete(f"{_url(item)}/{evidence_id}")
        assert res.status_code == 403
        assert res.json()["detail"] == "只有作者或项目管理员可以删除该证据"
        still_there = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert still_there == 1

    async def test_save_requires_current_revision(self, client, item):
        http, _ = client
        res = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 2},
        )
        assert res.status_code == 409
        assert res.json()["detail"] == "事项已更新，请刷新后确认当前版本"

    async def test_old_revision_evidence_is_stale_and_excluded(self, client, db_session, item):
        http, _ = client
        saved = await http.post(
            _url(item),
            json={"kind": "human_conclusion", "verdict": "pass", "note": "旧版本已通过", "expected_revision": 1},
        )
        assert saved.status_code == 201
        item.revision = 2
        await db_session.flush()

        listing = (await http.get(_url(item))).json()
        assert listing["work_item_revision"] == 2
        assert [entry["stale"] for entry in listing["items"]] == [True]
        assert listing["summary"]["conclusion"] == "unknown"
        assert listing["summary"]["current_count"] == 0
        assert listing["summary"]["stale_count"] == 1
        assert listing["summary"]["kinds_present"] == []

    async def test_failed_test_forces_not_satisfied_with_conflict(self, client, item):
        http, _ = client
        assert (
            await http.post(
                _url(item),
                json={"kind": "human_conclusion", "verdict": "pass", "note": "看着没问题", "expected_revision": 1},
            )
        ).status_code == 201
        assert (
            await http.post(
                _url(item),
                json={
                    "kind": "test_result",
                    "test_name": "pytest tests/test_acceptance_evidence.py",
                    "test_status": "failed",
                    "expected_revision": 1,
                },
            )
        ).status_code == 201

        summary = (await http.get(_url(item))).json()["summary"]
        assert summary["conclusion"] == "not_satisfied"
        assert summary["conflicts"] == ["current_revision_has_conflicting_conclusions"]
        assert summary["kinds_present"] == ["test_result", "human_conclusion"]
        assert summary["missing_kinds"] == ["pull_request", "commit"]
        assert summary["self_reported"] is True

    async def test_resubmission_after_revision_bump_is_accepted(
        self, client, db_session, item
    ):
        """The same confirmation re-filed for a new revision is new evidence.

        The fingerprint therefore includes the revision it was filed against;
        otherwise the second confirmation collapses onto the first (stale) row
        and the item can never be confirmed again.
        """
        http, _ = client
        body = {
            "kind": "human_conclusion",
            "verdict": "pass",
            "note": "一版通过",
            "expected_revision": 1,
        }
        first = await http.post(_url(item), json=body)
        assert first.status_code == 201

        item.revision = 2
        await db_session.flush()

        again = await http.post(_url(item), json={**body, "expected_revision": 2})
        assert again.status_code == 201
        assert again.json()["id"] != first.json()["id"]
        assert again.json()["work_item_revision"] == 2

        listing = (await http.get(_url(item))).json()
        # Two rows filed within the same second tie on created_at and are then
        # ordered by id, so assert per-row staleness instead of list position.
        stale_by_id = {entry["id"]: entry["stale"] for entry in listing["items"]}
        assert stale_by_id == {first.json()["id"]: True, again.json()["id"]: False}
        assert listing["summary"]["conclusion"] == "satisfied"
        assert listing["summary"]["stale_count"] == 1

    async def test_cas_penetration_is_blocked(self, client, db_session, item, monkeypatch):
        """A stale revision read must not let the save through.

        The caller read revision 2, another writer committed revision 3, and
        only then did the save arrive. The revision check must be answered by
        the locked row (or the insert guard), not by the earlier read.
        """
        http, _ = client
        item.revision = 3
        await db_session.flush()

        stale_snapshot = types.SimpleNamespace(
            id=item.id, revision=2, project_id=item.project_id
        )

        async def stale_view(db, principal, work_item_id, action=None):
            return stale_snapshot

        monkeypatch.setattr(evidence_service, "get_visible_work_item", stale_view)
        res = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 2},
        )
        assert res.status_code == 409
        remaining = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert remaining == 0

    async def test_concurrent_duplicate_insert_returns_existing(
        self, client, db_session, item, monkeypatch
    ):
        """Two identical saves racing must not surface a unique violation."""
        http, _ = client
        body = {
            "kind": "commit",
            "sha": "abc1234",
            "expected_revision": 1,
        }
        payload = evidence_service.AcceptanceEvidenceCreate(**body)
        fingerprint = evidence_service._fingerprint(payload, 1)
        existing = WorkItemAcceptanceEvidence(
            project_id=item.project_id,
            work_item_id=item.id,
            kind="commit",
            sha="abc1234",
            fingerprint=fingerprint,
            work_item_revision=1,
            created_by=item.reporter_id,
        )
        db_session.add(existing)
        await db_session.flush()
        existing_id = str(existing.id)

        real_lookup = evidence_service._find_existing
        calls = {"count": 0}

        async def lookup_that_missed_once(db, work_item_id, wanted_fingerprint):
            calls["count"] += 1
            if calls["count"] == 1:
                return None  # the racing row was committed after this point
            return await real_lookup(db, work_item_id, wanted_fingerprint)

        monkeypatch.setattr(
            evidence_service, "_find_existing", lookup_that_missed_once
        )
        res = await http.post(_url(item), json=body)
        assert res.status_code == 200
        assert res.json()["id"] == existing_id
        stored = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert stored == 1

    async def test_agent_cannot_delete_evidence(self, client, db_session, item):
        http, state = client
        created = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 1},
        )
        evidence_id = created.json()["id"]
        agent = await _add_user(db_session, "agent-deleter", user_kind=UserKind.agent.value)
        await _add_member(db_session, item.project_id, agent, "owner")
        state["user"] = agent
        res = await http.delete(f"{_url(item)}/{evidence_id}")
        assert res.status_code == 403
        assert res.json()["detail"] == "自动化身份不能删除人工验收证据"
        still_there = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert still_there == 1

    async def test_author_without_edit_cannot_delete(
        self, client, db_session, item, seed_user
    ):
        http, _ = client
        created = await http.post(
            _url(item),
            json={"kind": "commit", "sha": "abc1234", "expected_revision": 1},
        )
        evidence_id = created.json()["id"]

        # The author keeps authorship but loses work_items.edit on the project.
        other_owner = await _add_user(db_session, "new-owner")
        item_project = await db_session.get(Project, item.project_id)
        item_project.owner_id = other_owner.id
        await _add_member(db_session, item.project_id, seed_user, "member")
        db_session.add(
            RolePermission(
                project_id=item.project_id,
                role="member",
                resource=PermissionResource.work_items.value,
                action=PermissionAction.edit.value,
                allowed=False,
            )
        )
        await db_session.flush()
        # The session memoizes permission verdicts; a permission write must
        # drop them the way the application does.
        invalidate_permission_cache(db_session)

        res = await http.delete(f"{_url(item)}/{evidence_id}")
        assert res.status_code == 403
        still_there = await db_session.scalar(
            select(func.count())
            .select_from(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
        )
        assert still_there == 1

    async def test_blank_text_fields_rejected(self, client, item):
        http, _ = client
        blank_note = await http.post(
            _url(item),
            json={
                "kind": "human_conclusion",
                "verdict": "pass",
                "note": "   ",
                "expected_revision": 1,
            },
        )
        assert blank_note.status_code == 422
        blank_test_name = await http.post(
            _url(item),
            json={
                "kind": "test_result",
                "test_name": "\t ",
                "test_status": "passed",
                "expected_revision": 1,
            },
        )
        assert blank_test_name.status_code == 422
        blank_title = await http.post(
            _url(item),
            json={
                "kind": "pull_request",
                "url": "https://example.test/pull/1",
                "title": "  ",
                "expected_revision": 1,
            },
        )
        assert blank_title.status_code == 422

    async def test_unknown_field_rejected(self, client, item):
        http, _ = client
        res = await http.post(
            _url(item),
            json={
                "kind": "commit",
                "sha": "abc1234",
                "expected_revision": 1,
                "screenshot": "https://example.test/x.png",
            },
        )
        assert res.status_code == 422

    async def test_only_pr_evidence_concludes_unknown(self, client, item):
        http, _ = client
        assert (
            await http.post(
                _url(item),
                json={
                    "kind": "pull_request",
                    "url": "https://example.test/pull/9",
                    "title": "PR 9",
                    "expected_revision": 1,
                },
            )
        ).status_code == 201
        listing = (await http.get(_url(item))).json()
        summary = listing["summary"]
        assert summary["conclusion"] == "unknown"
        assert summary["kinds_present"] == ["pull_request"]
        assert summary["missing_kinds"] == ["commit", "test_result", "human_conclusion"]
        assert summary["conflicts"] == []
        assert isinstance(listing["items"][0]["created_at"], str)
        datetime.fromisoformat(listing["items"][0]["created_at"])
