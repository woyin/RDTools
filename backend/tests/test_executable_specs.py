"""Executable spec model + GWT parsing + verification tests (S01, R21)."""

import uuid

import pytest

from app.models.executable_spec import ExecutableSpec, SpecStatus
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.specs import (
    ExecutableSpecCreate,
    SpecValidationError,
    build_spec,
    list_specs_for_work_item,
    parse_gwt_text,
    parse_specs_from_payload,
    replace_specs_for_work_item,
    summarize_verification,
    verify_spec,
)


@pytest.mark.asyncio
async def test_changed_assertion_invalidates_passed_rule(db_session, seed_project, seed_user):
    item = WorkItem(project_id=seed_project.id, reporter_id=seed_user.id, title="Versioned rule")
    db_session.add(item)
    await db_session.flush()
    rule_id = uuid.uuid4()
    common = dict(rule_id=rule_id, then_clause="status matches", assertion_type="api_contract", verification_method="manual")
    original = await replace_specs_for_work_item(db_session, item.id, [
        ExecutableSpecCreate(**common, assertion_payload={"method": "GET", "path": "/health", "expected": 200})
    ])
    await verify_spec(db_session, original[0].id, passed=True)
    original_hash = original[0].content_hash
    changed = await replace_specs_for_work_item(db_session, item.id, [
        ExecutableSpecCreate(**common, assertion_payload={"method": "GET", "path": "/health", "expected": 500})
    ])
    assert changed[0].rule_id == rule_id
    assert changed[0].status == "unverified"
    assert changed[0].last_verified_at is None
    assert changed[0].content_hash != original_hash
    assert changed[0].rule_version == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [None, {"pattern": "^ok$"}])
async def test_unavailable_automatic_verification_cannot_pass(db_session, seed_project, seed_user, payload):
    item = WorkItem(project_id=seed_project.id, reporter_id=seed_user.id, title="No runner")
    db_session.add(item)
    await db_session.flush()
    rules = await replace_specs_for_work_item(db_session, item.id, [ExecutableSpecCreate(
        then_clause="output is ok", assertion_type="regex_output", assertion_payload=payload,
        auto_verifiable=True,
    )])
    assert rules[0].auto_verifiable is False
    assert rules[0].verification_unavailable_reason == (
        "missing_assertion_payload" if payload is None else "unsupported:regex_output"
    )
    with pytest.raises(ValueError, match="automatic verification requires"):
        await verify_spec(db_session, rules[0].id, passed=True)
    assert rules[0].status == "unverified"


@pytest.mark.asyncio
async def test_normalization_preserves_pass_but_verification_method_change_does_not(db_session, seed_project, seed_user):
    item = WorkItem(project_id=seed_project.id, reporter_id=seed_user.id, title="Canonical rule")
    db_session.add(item)
    await db_session.flush()
    rule_id = uuid.uuid4()
    common = dict(rule_id=rule_id, assertion_type="api_contract")
    original = await replace_specs_for_work_item(db_session, item.id, [ExecutableSpecCreate(
        **common, then_clause="  status matches  ", verification_method="manual",
        assertion_payload={"path": "/health", "expected": 200},
    )])
    await verify_spec(db_session, original[0].id, passed=True)
    digest = original[0].content_hash
    reordered = ExecutableSpecCreate(
        **common, then_clause="status matches", verification_method="manual", auto_verifiable=True,
        assertion_payload={"expected": 200, "method": "GET", "path": "/health"},
    )
    same = await replace_specs_for_work_item(db_session, item.id, [reordered])
    assert same[0].status == "passed"
    assert same[0].content_hash == digest
    assert same[0].rule_version == 1
    changed = await replace_specs_for_work_item(db_session, item.id, [
        reordered.model_copy(update={"verification_method": "automated"})
    ])
    assert changed[0].status == "unverified"
    assert changed[0].rule_version == 2
    assert changed[0].content_hash != digest
    assert changed[0].last_verified_at is None


@pytest.mark.asyncio
async def test_work_item_binds_multiple_rules_with_independent_status(db_session):
    owner = User(
        username=f"spec-{uuid.uuid4().hex[:8]}",
        email=f"spec-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(owner)
    await db_session.flush()
    project = Project(
        name=f"SPEC-{uuid.uuid4().hex[:6]}",
        key=f"SP{uuid.uuid4().hex[:4].upper()}",
        owner_id=owner.id,
    )
    db_session.add(project)
    await db_session.flush()
    item = WorkItem(
        project_id=project.id,
        reporter_id=owner.id,
        title="Structured spec carrier",
        status=WorkItemStatus.in_progress.value,
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)

    stable_rule = uuid.uuid4()
    created = await replace_specs_for_work_item(
        db_session,
        item.id,
        [
            ExecutableSpecCreate(
                rule_id=stable_rule,
                given_clause="a logged-in user",
                when_clause="the user submits a valid form",
                then_clause="the API returns 201",
                assertion_type="api_contract",
                assertion_payload={"path": "/form", "expected": 201},
                verification_method="manual",
            ),
            ExecutableSpecCreate(
                given_clause="",
                when_clause="",
                then_clause="the reviewer confirms the layout manually",
            ),
        ],
    )
    await db_session.commit()
    assert len(created) == 2
    assert created[0].auto_verifiable is False
    assert created[1].auto_verifiable is False

    # Independent verification of one rule.
    await verify_spec(db_session, created[0].id, passed=True)
    await db_session.commit()

    rules = await list_specs_for_work_item(db_session, item.id)
    assert len(rules) == 2
    assert rules[0].status == SpecStatus.passed.value
    assert rules[0].last_verified_at is not None
    assert rules[1].status == SpecStatus.unverified.value

    # Replacing with the same rule content preserves verification state.
    replaced = await replace_specs_for_work_item(
        db_session,
        item.id,
        [
            ExecutableSpecCreate(
                rule_id=stable_rule,
                given_clause="a logged-in user",
                when_clause="the user submits a valid form",
                then_clause="the API returns 201",
                assertion_type="api_contract",
                assertion_payload={"expected": 201, "method": "GET", "path": "/form"},
                verification_method="manual",
            ),
        ],
    )
    await db_session.commit()
    assert replaced[0].status == SpecStatus.passed.value
    assert replaced[0].rule_version == 1


def test_parse_gwt_text_handles_english_and_chinese():
    english = parse_gwt_text("Given a cart when checkout completes then an order is created")
    assert english == {
        "given_clause": "a cart",
        "when_clause": "checkout completes",
        "then_clause": "an order is created",
    }
    chinese = parse_gwt_text("假设用户已登录 当提交表单 则 返回 201")
    assert chinese["given_clause"] == "用户已登录"
    assert chinese["when_clause"] == "提交表单"
    assert chinese["then_clause"] == "返回 201"
    bare = parse_gwt_text("响应时间低于 200ms")
    assert bare["then_clause"] == "响应时间低于 200ms"
    assert bare["given_clause"] == ""


def test_auto_verifiable_requires_machine_assertion():
    with pytest.raises(ValueError, match="machine-readable"):
        build_spec(
            uuid.uuid4(),
            ExecutableSpecCreate(
                then_clause="looks good", assertion_type="manual_observation", auto_verifiable=True
            ),
        )
    spec = build_spec(
        uuid.uuid4(),
        ExecutableSpecCreate(
            then_clause="regex matches",
            assertion_type="regex_output",
            assertion_payload={"pattern": "^ok$"},
        ),
    )
    spec.validate()
    assert spec.auto_verifiable is False
    assert spec.verification_unavailable_reason == "unsupported:regex_output"


def test_missing_then_clause_is_rejected():
    with pytest.raises(ValueError, match="then_clause"):
        build_spec(uuid.uuid4(), ExecutableSpecCreate(then_clause="   "))


@pytest.mark.parametrize(("assertion_type", "payload"), [
    ("api_contract", {"method": "GET", "path": "/health", "expected": "200"}),
    ("api_contract", {"method": "GET", "path": "/health", "expected": True}),
    ("api_contract", {"method": "GET", "path": "/health", "expected": 600}),
    ("api_contract", {"method": "GET", "path": "https://example.test", "expected": 200}),
    ("api_contract", {"expected": 200}),
    ("regex_output", {"pattern": "["}),
    ("regex_output", {"pattern": "ok", "command": "arbitrary shell"}),
    ("unit_test", {"check_id": "pytest", "test_ids": []}),
    ("unit_test", {"check_id": "pytest", "test_ids": [42]}),
    ("manual_observation", {"passed": True}),
])
def test_assertion_payload_is_strictly_validated(assertion_type, payload):
    with pytest.raises(ValueError):
        build_spec(uuid.uuid4(), ExecutableSpecCreate(
            then_clause="an outcome", assertion_type=assertion_type, assertion_payload=payload
        ))


def test_parse_specs_from_payload_accepts_strings_and_dicts():
    parsed = parse_specs_from_payload(
        [
            "Given X when Y then Z",
            {
                "text": "response must be json",
                "assertion_type": "regex_output",
                "assertion_payload": {"pattern": "json"},
            },
        ]
    )
    assert len(parsed) == 2
    assert parsed[0].then_clause == "Z"
    assert parsed[1].resolved_auto_verifiable() is False
    with pytest.raises(SpecValidationError):
        parse_specs_from_payload([42])


def test_summarize_verification_counts_and_all_passed():
    passed = ExecutableSpec(
        work_item_id=uuid.uuid4(), rule_id=uuid.uuid4(), then_clause="a", status="passed"
    )
    failed = ExecutableSpec(
        work_item_id=uuid.uuid4(), rule_id=uuid.uuid4(), then_clause="b", status="failed",
        auto_verifiable=True,
    )
    pending = ExecutableSpec(
        work_item_id=uuid.uuid4(), rule_id=uuid.uuid4(), then_clause="c"
    )
    summary = summarize_verification([passed, failed, pending])
    assert summary == {
        "total": 3,
        "passed": 1,
        "failed": 1,
        "unverified": 1,
        "auto_verifiable": 1,
        "all_passed": False,
    }
    ok = summarize_verification([passed])
    assert ok["all_passed"] is True
    empty = summarize_verification([])
    assert empty["all_passed"] is False and empty["total"] == 0
