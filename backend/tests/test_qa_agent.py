"""QA Agent test synthesis tests (A12, R28)."""

import uuid

import pytest

from app.ai.agents.qa_agent import (
    QASynthesisResult,
    SynthesizedTest,
    synthesize_boundary_tests,
    synthesize_pytest_for_spec,
    synthesize_tests_for_specs,
    verify_red_green,
    verify_syntax,
)
from app.models.executable_spec import ExecutableSpec


def _spec(**overrides) -> ExecutableSpec:
    kwargs = dict(
        work_item_id=uuid.uuid4(),
        rule_id=uuid.uuid4(),
        given_clause="a registered user",
        when_clause="the form is submitted",
        then_clause="the API returns 201",
        assertion_type="api_contract",
        auto_verifiable=True,
    )
    kwargs.update(overrides)
    return ExecutableSpec(**kwargs)


def test_generated_pytest_compiles_and_encodes_gwt():
    spec = _spec()
    test = synthesize_pytest_for_spec(spec)
    assert verify_syntax(test) is True
    assert test.syntax_valid is True
    assert test.name.startswith("test_rule_")
    assert spec.given_clause in test.code
    assert spec.when_clause in test.code
    assert spec.then_clause in test.code
    assert "assert result is not None" in test.code


def test_boundary_tests_generated_and_compilable():
    spec = _spec()
    tests = synthesize_boundary_tests(spec)
    assert {t.name.split("_")[2] for t in tests} == {"empty", "oversized", "repeat"}
    for t in tests:
        assert verify_syntax(t) is True


def test_red_green_verification_requires_fail_then_pass():
    test = SynthesizedTest(rule_id="r", name="t", code="x = 1\n", syntax_valid=True)
    # Fails before, passes after: true TDD gate.
    assert verify_red_green(test, failed_before_change=True, passed_after_change=True).verification == "red_green_verified"
    # Passes before the change: test is vacuous, gate fails.
    assert verify_red_green(test, failed_before_change=False, passed_after_change=True).verification == "failed"
    # Fails after the change: broken.
    assert verify_red_green(test, failed_before_change=True, passed_after_change=False).verification == "failed"


def test_no_runtime_degrades_to_syntax_only_never_claimed_pass():
    test = SynthesizedTest(rule_id="r", name="t", code="x = 1\n", syntax_valid=True)
    verdict = verify_red_green(test, failed_before_change=False, passed_after_change=False)
    assert verdict.verification == "syntax_only"


def test_syntax_error_marks_failed():
    test = SynthesizedTest(rule_id="r", name="t", code="def broken(:\n")
    assert verify_syntax(test) is False
    assert verify_red_green(test, failed_before_change=False, passed_after_change=False).verification == "failed"


@pytest.mark.asyncio
async def test_synthesis_skips_non_verifiable_rules():
    auto = _spec()
    manual = _spec(auto_verifiable=False, assertion_type="manual_observation",
                   then_clause="reviewer confirms layout")
    result = await synthesize_tests_for_specs([auto, manual], include_boundaries=False)
    assert isinstance(result, QASynthesisResult)
    assert len(result.tests) == 1
    assert result.tests[0].rule_id == str(auto.rule_id)
    assert result.skipped_rules == [
        {"rule_id": str(manual.rule_id), "reason": "not auto_verifiable"}
    ]


@pytest.mark.asyncio
async def test_synthesis_with_boundaries_yields_four_per_rule():
    result = await synthesize_tests_for_specs([_spec()], include_boundaries=True)
    assert len(result.tests) == 4  # 1 main + 3 boundaries
    assert all(t.syntax_valid for t in result.tests)
    assert all(t.verification == "not_run" for t in result.tests)
