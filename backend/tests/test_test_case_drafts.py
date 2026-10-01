"""AI Draft lifecycle tests: test case draft generate/adopt/reject and
test run summary draft/adoption."""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.main import app

GENERATED = {
    "test_cases": [
        {"title": "登录-正常流程", "steps": "1. 输入账号密码\n2. 提交", "expected": "登录成功"},
        {"title": "登录-密码错误", "steps": "1. 输入错误密码\n2. 提交", "expected": "提示失败"},
        {"steps": "无标题的无效条目，应被跳过"},
    ]
}


class MockProvider(AIProvider):
    def __init__(self, response: str):
        self.response = response

    async def chat_completion(self, messages, **kwargs):
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


def _override_ai_service(response: str):
    return lambda: AIService(provider=MockProvider(response))


@pytest.fixture
def ai_overrides(seed_user):
    app.dependency_overrides[get_ai_service] = _override_ai_service(json.dumps(GENERATED))
    yield
    app.dependency_overrides.pop(get_ai_service, None)


async def _client(app_instance):
    transport = ASGITransport(app=app_instance)
    return AsyncClient(transport=transport, base_url="http://testserver")


async def _create_requirement(client, project_id: str, title: str = "登录功能") -> str:
    # JR-M08: requirements are requirement-kind work items.
    r = await client.post(
        "/api/v1/work-items",
        json={
            "project_id": project_id, "title": title, "description": "用户登录",
            "type": "story", "requirement_kind": "functional",
        },
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


@pytest.mark.asyncio
async def test_generate_draft_persists_payload(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        req_id = await _create_requirement(c, pid)

        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": req_id, "test_type": "functional"},
        )
        assert r.status_code == 201
        body = r.json()
        assert body["accepted"] is None
        assert body["project_id"] == pid
        assert len(body["payload"]["test_cases"]) == 3

        r = await c.get(f"/api/v1/test-cases/drafts?project_id={pid}")
        assert r.status_code == 200
        assert len(r.json()) == 1


@pytest.mark.asyncio
async def test_generate_draft_from_work_item(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/", json={"title": "登录事项", "project_id": pid}
        )
        wi_id = r.json()["id"]

        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"work_item_id": wi_id, "test_type": "functional"},
        )
        assert r.status_code == 201
        assert r.json()["work_item_id"] == wi_id


@pytest.mark.asyncio
async def test_acceptance_coverage_is_filtered_reviewed_and_persisted_on_adoption(
    db_session, app_client, seed_project
):
    from sqlalchemy import select
    from app.models.test_case import TestCase

    response = {
        "test_cases": [{
            "title": "必须校验验证码",
            "steps": "输入错误验证码并提交",
            "expected": "提示验证码无效",
            "covered_acceptance_item_ids": ["ac-1", "hallucinated"],
        }]
    }
    app.dependency_overrides[get_ai_service] = _override_ai_service(json.dumps(response))
    async with await _client(app_client) as client:
        created = await client.post("/api/v1/work-items/", json={
            "title": "注册验证码",
            "project_id": str(seed_project.id),
            "type": "requirement",
            "acceptance_items": [
                {"id": "ac-1", "text": "错误验证码不得创建账号"},
                {"id": "ac-2", "text": "验证码过期后可重新获取"},
            ],
        })
        assert created.status_code == 201, created.text
        work_item_id = created.json()["id"]
        generated = await client.post("/api/v1/test-cases/drafts/generate", json={
            "work_item_id": work_item_id,
            "test_type": "functional",
            "acceptance_item_ids": ["ac-1"],
        })
        assert generated.status_code == 201, generated.text
        draft = generated.json()
        assert draft["payload"]["acceptance_items"] == [
            {"id": "ac-1", "text": "错误验证码不得创建账号"},
        ]
        assert draft["payload"]["test_cases"][0]["covered_acceptance_item_ids"] == ["ac-1"]

        forged = await client.put(
            f"/api/v1/test-cases/drafts/{draft['id']}",
            json={
                "expected_revision": 1,
                "items": [{
                    "item_id": draft["payload"]["test_cases"][0]["item_id"],
                    "title": "必须校验验证码",
                    "covered_acceptance_item_ids": ["ac-2"],
                }],
            },
        )
        assert forged.status_code == 422

        reviewed = await client.put(
            f"/api/v1/test-cases/drafts/{draft['id']}",
            json={
                "expected_revision": 1,
                "items": [{
                    "item_id": draft["payload"]["test_cases"][0]["item_id"],
                    "title": "必须校验验证码",
                    "steps": "输入错误验证码并提交",
                    "expected_result": "提示验证码无效",
                    "covered_acceptance_item_ids": ["ac-1"],
                }],
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        adopted = await client.post(
            f"/api/v1/test-cases/drafts/{draft['id']}/adopt",
            json={"expected_revision": 2, "operation_id": "coverage-adopt"},
        )
        assert adopted.status_code == 200, adopted.text
        cases = list((await db_session.scalars(
            select(TestCase).where(TestCase.work_item_id == uuid.UUID(work_item_id))
        )).all())
        assert len(cases) == 1
        assert cases[0].covered_acceptance_item_ids == ["ac-1"]


@pytest.mark.asyncio
async def test_test_draft_feature_disable_blocks_provider_call(app_client, seed_project):
    class CountingProvider(AIProvider):
        def __init__(self):
            self.calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            return json.dumps(GENERATED)

        async def stream_completion(self, messages, **kwargs):
            yield ""

    provider = CountingProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    seed_project.ai_settings = {"enabled_features": {"test.draft": False}}
    async with await _client(app_client) as client:
        created = await client.post("/api/v1/work-items/", json={
            "title": "功能需求", "project_id": str(seed_project.id),
        })
        response = await client.post("/api/v1/test-cases/drafts/generate", json={
            "work_item_id": created.json()["id"], "test_type": "functional",
        })
    assert response.status_code == 403
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_generate_draft_requires_source(db_session, app_client, seed_project, ai_overrides):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-cases/drafts/generate", json={"test_type": "functional"}
        )
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_adopt_draft_creates_formal_cases(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        req_id = await _create_requirement(c, pid)
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": req_id, "test_type": "functional"},
        )
        draft_id = r.json()["id"]

        r = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert r.status_code == 200
        adopted_ids = r.json()["adopted_case_ids"]
        # The entry without a title is skipped.
        assert len(adopted_ids) == 2

        r = await c.get(f"/api/v1/test-cases/?project_id={pid}")
        assert r.status_code == 200
        cases = {tc["id"]: tc for tc in r.json()}
        for case_id in adopted_ids:
            assert cases[case_id]["ai_generated"] is True
            assert cases[case_id]["status"] == "ready"
            assert cases[case_id]["work_item_id"] == req_id

        # Pending list is empty after adoption.
        r = await c.get(f"/api/v1/test-cases/drafts?project_id={pid}")
        assert r.json() == []

        # Double adoption is rejected.
        r = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert r.status_code == 409


@pytest.mark.asyncio
async def test_reject_draft_records_feedback(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        req_id = await _create_requirement(c, pid)
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": req_id},
        )
        draft_id = r.json()["id"]

        r = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/reject",
            json={"feedback": "覆盖不足"},
        )
        assert r.status_code == 200
        assert r.json()["accepted"] is False
        assert r.json()["feedback"] == "覆盖不足"

        r = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert r.status_code == 409

        # No formal cases were created.
        r = await c.get(f"/api/v1/test-cases/?project_id={pid}")
        assert r.json() == []


@pytest.mark.asyncio
async def test_run_summary_is_draft_until_adopted(db_session, app_client, seed_project, ai_overrides):
    pid = str(seed_project.id)
    app.dependency_overrides[get_ai_service] = _override_ai_service("质量摘要：全部通过。")
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-runs/", json={"project_id": pid, "name": "Summary Run"}
        )
        run_id = r.json()["id"]

        r = await c.post(f"/api/v1/test-runs/{run_id}/summary", json={})
        assert r.status_code == 200
        assert r.json()["summary"] == "质量摘要：全部通过。"
        assert r.json()["adopted"] is False

        # Draft was not written to the run.
        r = await c.get(f"/api/v1/test-runs/{run_id}")
        assert r.json()["summary"] is None

        r = await c.post(
            f"/api/v1/test-runs/{run_id}/summary/adopt",
            json={"summary": "质量摘要：全部通过。"},
        )
        assert r.status_code == 200

        r = await c.get(f"/api/v1/test-runs/{run_id}")
        assert r.json()["summary"] == "质量摘要：全部通过。"


# --- D02: draft versioning and adoption receipts -----------------------------


@pytest.mark.asyncio
async def test_generated_draft_carries_version_and_provenance(
    db_session, app_client, seed_project, seed_user, ai_overrides
):
    async with await _client(app_client) as c:
        requirement_id = await _create_requirement(c, str(seed_project.id))
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": requirement_id, "test_type": "functional"},
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["revision"] == 1
        assert body["prompt_version"] == "testing.generate_test_cases"
        assert body["generation_mode"]  # provider class recorded
        # Every entry carries a stable item_id.
        item_ids = [item["item_id"] for item in body["payload"]["test_cases"]]
        assert len(item_ids) == len(GENERATED["test_cases"])
        assert all(item_ids)

        # original_payload is retained server-side.
        from sqlalchemy import select as _select

        from app.models.test_case_draft import TestCaseDraft

        row = (
            await db_session.execute(
                _select(TestCaseDraft).where(TestCaseDraft.id == body["id"])
            )
        ).scalar_one()
        assert row.original_payload == row.payload
        assert row.source_hash  # 64-char sha256
        assert len(row.source_hash) == 64


@pytest.mark.asyncio
async def test_legacy_draft_read_reports_unknown_provenance(
    db_session, app_client, seed_project, seed_user
):
    """A pre-D02 row (NULL provenance) stays readable with unknown markers."""
    from app.models.test_case_draft import TestCaseDraft

    legacy = TestCaseDraft(
        project_id=seed_project.id,
        suggested_by=seed_user.id,
        test_type="functional",
        payload={"test_cases": [{"title": "legacy case"}]},
    )
    db_session.add(legacy)
    await db_session.commit()

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/test-cases/drafts")
        assert r.status_code == 200
        bodies = [d for d in r.json() if d["id"] == str(legacy.id)]
        assert len(bodies) == 1
        body = bodies[0]
        assert body["revision"] == 1
        assert body["prompt_version"] == "unknown"
        assert body["generation_mode"] is None
        assert body["source_hash"] is None


@pytest.mark.asyncio
async def test_adoption_receipt_unique_per_draft_and_operation(db_session, seed_user, seed_project):
    from sqlalchemy.exc import IntegrityError

    from app.models.draft_adoption import DraftAdoption

    receipt = DraftAdoption(
        draft_id=uuid.uuid4(),
        operation_id="op-1",
        request_hash="a" * 64,
        decision=True,
        decided_by=seed_user.id,
        created_case_ids=[str(uuid.uuid4())],
    )
    db_session.add(receipt)
    await db_session.flush()

    clone = DraftAdoption(
        draft_id=receipt.draft_id,
        operation_id="op-1",  # same draft + same operation id
        request_hash="b" * 64,  # different request content
        decision=True,
        decided_by=seed_user.id,
    )
    db_session.add(clone)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # Decisions without an operation id never collide.
    db_session.add(
        DraftAdoption(
            draft_id=receipt.draft_id,
            operation_id=None,
            decision=False,
            decided_by=seed_user.id,
        )
    )
    db_session.add(
        DraftAdoption(
            draft_id=receipt.draft_id,
            operation_id=None,
            decision=False,
            decided_by=seed_user.id,
        )
    )
    await db_session.flush()


# --- D03: atomic adoption with receipts and the decision ledger --------------


async def _generate_draft_id(client, project_id: str) -> str:
    requirement_id = await _create_requirement(client, project_id)
    r = await client.post(
        "/api/v1/test-cases/drafts/generate",
        json={"requirement_id": requirement_id, "test_type": "functional"},
    )
    assert r.status_code == 201
    return r.json()["id"]


@pytest.mark.asyncio
async def test_repeated_idempotent_adoption_returns_original_receipt(
    db_session, app_client, seed_project, ai_overrides
):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        body = {"operation_id": "op-adopt-1", "expected_revision": 1}
        first = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt", json=body)
        assert first.status_code == 200, first.text
        first_payload = first.json()
        assert first_payload["replayed"] is False
        assert first_payload["receipt_id"] is not None

        second = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt", json=body
        )
        assert second.status_code == 200, second.text
        second_payload = second.json()
        assert second_payload["replayed"] is True
        assert second_payload["adopted_case_ids"] == first_payload["adopted_case_ids"]

        from sqlalchemy import select

        from app.models.test_case import TestCase

        cases = (
            await db_session.execute(
                select(TestCase).where(TestCase.id.in_(first_payload["adopted_case_ids"]))
            )
        ).scalars().all()
        assert len(cases) == len(first_payload["adopted_case_ids"])


@pytest.mark.asyncio
async def test_same_operation_id_with_different_content_rejected(
    db_session, app_client, seed_project, ai_overrides
):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        first = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt",
            json={"operation_id": "op-x", "expected_revision": 1},
        )
        assert first.status_code == 200

        clash = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt",
            json={"operation_id": "op-x", "expected_revision": 2},
        )
        assert clash.status_code == 409


@pytest.mark.asyncio
async def test_legacy_repeat_adoption_still_conflicts(
    db_session, app_client, seed_project, ai_overrides
):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        first = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert first.status_code == 200
        repeat = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert repeat.status_code == 409


@pytest.mark.asyncio
async def test_ledger_failure_rolls_back_entire_adoption(
    db_session, app_client, seed_project, seed_user, ai_overrides, monkeypatch
):
    import app.testing.service as testing_service_mod

    async def boom(*args, **kwargs):
        raise RuntimeError("ledger storage failure")

    monkeypatch.setattr(testing_service_mod, "record_decision", boom)

    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        # Commit the draft so only the failed adoption is rolled back below.
        await db_session.commit()
        response = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert response.status_code == 500

    # The overridden get_db does not roll back on error; undo the aborted
    # transaction to verify nothing survived it.
    await db_session.rollback()

    from sqlalchemy import select

    from app.models.test_case import TestCase
    from app.models.test_case_draft import TestCaseDraft

    draft = await db_session.get(TestCaseDraft, uuid.UUID(draft_id))
    assert draft.accepted is None  # undecided again after rollback
    cases = (
        await db_session.execute(select(TestCase).where(TestCase.project_id == seed_project.id))
    ).scalars().all()
    assert cases == []


# --- D04: persisted draft edits ----------------------------------------------


@pytest.mark.asyncio
async def test_edit_persists_and_keeps_stable_item_ids(
    db_session, app_client, seed_project, ai_overrides
):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        fetched = await c.get("/api/v1/test-cases/drafts")
        draft = next(d for d in fetched.json() if d["id"] == draft_id)
        original_item_id = draft["payload"]["test_cases"][0]["item_id"]

        edited = await c.put(
            f"/api/v1/test-cases/drafts/{draft_id}",
            json={
                "expected_revision": 1,
                "items": [
                    {
                        "item_id": original_item_id,
                        "title": "登录-正常流程（编辑后）",
                        "steps": "1. 打开应用",
                        "expected_result": "进入首页",
                    },
                    {"title": "全新条目"},
                ],
            },
        )
        assert edited.status_code == 200, edited.text
        payload = edited.json()["payload"]["test_cases"]
        assert payload[0]["item_id"] == original_item_id  # stable id kept
        assert payload[0]["title"] == "登录-正常流程（编辑后）"
        assert payload[1]["item_id"] not in (None, original_item_id)
        assert edited.json()["revision"] == 2

        # Edits survive a fresh read.
        reread = await c.get("/api/v1/test-cases/drafts")
        reread_draft = next(d for d in reread.json() if d["id"] == draft_id)
        assert reread_draft["payload"]["test_cases"][0]["title"] == "登录-正常流程（编辑后）"

        # original_payload still reflects the first generation.
        from sqlalchemy import select

        from app.models.test_case_draft import TestCaseDraft

        row = (
            await db_session.execute(
                select(TestCaseDraft).where(TestCaseDraft.id == uuid.UUID(draft_id))
            )
        ).scalar_one()
        assert "登录-正常流程" == row.original_payload["test_cases"][0]["title"]


@pytest.mark.asyncio
async def test_stale_edit_returns_409(db_session, app_client, seed_project, ai_overrides):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        stale = await c.put(
            f"/api/v1/test-cases/drafts/{draft_id}",
            json={"expected_revision": 99, "items": [{"title": "late"}]},
        )
        assert stale.status_code == 409


@pytest.mark.asyncio
async def test_decided_draft_cannot_be_edited(db_session, app_client, seed_project, ai_overrides):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        adopted = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert adopted.status_code == 200
        edit = await c.put(
            f"/api/v1/test-cases/drafts/{draft_id}",
            json={"expected_revision": 1, "items": [{"title": "overwrite"}]},
        )
        assert edit.status_code == 409


@pytest.mark.asyncio
async def test_invalid_entries_reported_not_dropped(
    db_session, app_client, seed_project, ai_overrides
):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        bad = await c.put(
            f"/api/v1/test-cases/drafts/{draft_id}",
            json={"expected_revision": 1, "items": [{"title": "   "}]},
        )
        assert bad.status_code == 422

        foreign_ref = await c.put(
            f"/api/v1/test-cases/drafts/{draft_id}",
            json={
                "expected_revision": 1,
                "items": [{"item_id": "no-such-entry", "title": "x"}],
            },
        )
        assert foreign_ref.status_code == 422
        assert "不属于该草稿" in foreign_ref.json()["detail"]


# --- D05: selection adoption and modified attribution -------------------------


@pytest.mark.asyncio
async def test_selection_adopts_only_target_cases(db_session, app_client, seed_project, ai_overrides):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        fetched = await c.get(f"/api/v1/test-cases/drafts/{draft_id}")
        items = fetched.json()["payload"]["test_cases"]
        first_id = items[0]["item_id"]

        response = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt",
            json={"item_ids": [first_id], "expected_revision": 1},
        )
        assert response.status_code == 200, response.text
        adopted = response.json()["adopted_case_ids"]
        assert len(adopted) == 1

        from sqlalchemy import select

        from app.models.test_case import TestCase

        cases = (
            await db_session.execute(select(TestCase).where(TestCase.project_id == seed_project.id))
        ).scalars().all()
        assert [str(tc.id) for tc in cases] == [str(cid) for cid in adopted]


@pytest.mark.asyncio
async def test_selection_cannot_reference_other_draft_entries(
    db_session, app_client, seed_project, ai_overrides
):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        other_draft_id = await _generate_draft_id(c, str(seed_project.id))
        other = await c.get(f"/api/v1/test-cases/drafts/{other_draft_id}")
        foreign_item = other.json()["payload"]["test_cases"][0]["item_id"]

        response = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt",
            json={"item_ids": [foreign_item], "expected_revision": 1},
        )
        assert response.status_code == 422
        assert "不属于该草稿" in response.json()["detail"]


@pytest.mark.asyncio
async def test_duplicate_selection_rejected(db_session, app_client, seed_project, ai_overrides):
    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        fetched = await c.get(f"/api/v1/test-cases/drafts/{draft_id}")
        first_id = fetched.json()["payload"]["test_cases"][0]["item_id"]
        response = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt",
            json={"item_ids": [first_id, first_id], "expected_revision": 1},
        )
        assert response.status_code == 422


@pytest.mark.asyncio
async def test_partial_selection_records_modified_decision(
    db_session, app_client, seed_project, ai_overrides
):
    import json as _json

    from sqlalchemy import select

    from app.models.ai_decision import AIDecisionEvent

    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        fetched = await c.get(f"/api/v1/test-cases/drafts/{draft_id}")
        items = fetched.json()["payload"]["test_cases"]
        selected = items[0]["item_id"]

        await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt",
            json={"item_ids": [selected], "expected_revision": 1},
        )

        event = (
            await db_session.execute(
                select(AIDecisionEvent).where(
                    AIDecisionEvent.subject_id == uuid.UUID(draft_id)
                )
            )
        ).scalar_one()
        assert event.decision == "modified"
        note = _json.loads(event.note)
        assert note["selected_item_ids"] == [selected]
        assert len(note["unselected_item_ids"]) == len(items) - 1


@pytest.mark.asyncio
async def test_full_untouched_adoption_records_accepted(db_session, app_client, seed_project, ai_overrides):
    from sqlalchemy import select

    from app.models.ai_decision import AIDecisionEvent

    async with await _client(app_client) as c:
        draft_id = await _generate_draft_id(c, str(seed_project.id))
        await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt", json={"expected_revision": 1})
        event = (
            await db_session.execute(
                select(AIDecisionEvent).where(
                    AIDecisionEvent.subject_id == uuid.UUID(draft_id)
                )
            )
        ).scalar_one()
        assert event.decision == "accepted"
        assert event.project_id == seed_project.id
        assert event.generation_batch_id == uuid.UUID(draft_id)
        assert event.task_type == "test_case_draft"
        assert event.prompt_version == "testing.generate_test_cases"
        assert event.generated_at is not None


@pytest.mark.asyncio
async def test_changed_source_requires_explicit_reconfirmation(
    db_session, app_client, seed_project, seed_user, ai_overrides
):
    from app.models.work_item import WorkItem

    work_item = WorkItem(
        title="Moving source", project_id=seed_project.id, reporter_id=seed_user.id
    )
    db_session.add(work_item)
    await db_session.commit()

    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"work_item_id": str(work_item.id), "test_type": "functional"},
        )
        assert r.status_code == 201
        draft_id = r.json()["id"]

        # The source changes after generation.
        from app.work_items.commands import update_work_item as _update_cmd
        from app.work_items.access import WorkItemPrincipal as _P
        from app.work_items.schemas import WorkItemUpdate as _WIU

        await _update_cmd(
            db_session, _P(seed_user), work_item.id, _WIU(description="changed")
        )
        await db_session.commit()

        silent = await c.post(f"/api/v1/test-cases/drafts/{draft_id}/adopt")
        assert silent.status_code == 409
        assert "来源已发生变化" in silent.json()["detail"]

        # Explicitly confirming the reviewed draft revision succeeds.
        confirmed = await c.post(
            f"/api/v1/test-cases/drafts/{draft_id}/adopt",
            json={"expected_revision": 1},
        )
        assert confirmed.status_code == 200
