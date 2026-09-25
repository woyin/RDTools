"""Executable spec model + GWT parsing + verification tests (S01, R21)."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
                auto_verifiable=True,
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
    assert created[0].auto_verifiable is True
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
                auto_verifiable=True,
            ),
        ],
    )
    await db_session.commit()
    assert replaced[0].status == SpecStatus.passed.value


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
    assert spec.auto_verifiable is True


def test_missing_then_clause_is_rejected():
    with pytest.raises(ValueError, match="then_clause"):
        build_spec(uuid.uuid4(), ExecutableSpecCreate(then_clause="   "))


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
    assert parsed[1].auto_verifiable is True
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
