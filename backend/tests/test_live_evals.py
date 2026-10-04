"""Offline contract tests for the opt-in live evaluation command."""

import json
import httpx
import pytest


def test_eval_configuration_is_read_from_runtime_settings_without_database(monkeypatch):
    from evals.config import load_model_config
    from app.core.config import Settings

    monkeypatch.setenv("CPA_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("CPA_API_KEY", "secret-test-credential")
    monkeypatch.setenv("CPA_MODELS", "vendor/model")
    provider = Settings().ai.providers.openai
    config = load_model_config()
    assert config.api_base == provider.api_base.rstrip("/")
    assert config.model == provider.model
    assert config.api_key == provider.api_key
    if config.api_key:
        assert config.api_key not in repr(config)


@pytest.mark.asyncio
async def test_live_adapter_uses_product_provider_and_records_usage_without_credentials():
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits
    from app.ai.agents.po_agent import analyze_requirement

    draft = {"clarification_questions": ["延迟目标是多少？"], "executable_specs": [
        {"given_clause": "登录用户", "when_clause": "查询", "then_clause": "返回结果",
         "assertion_type": "api_contract"}
    ] * 3, "edge_cases": ["空输入"]}

    def reply(request):
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert payload["model"] == "vendor/model"
        assert payload["max_tokens"] == 1000
        assert payload["stream"] is False
        return httpx.Response(200, json={
            "id": "completion-test", "object": "chat.completion", "created": 1,
            "model": "served/model", "choices": [{"index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(draft)}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50},
        })

    async with EvaluationProvider(
        ModelConfig("https://example.test/v1", "vendor/model", "secret-test-credential"),
        Limits(max_calls=1, max_output_tokens=1000), transport=httpx.MockTransport(reply),
    ) as provider:
        actual = await analyze_requirement("系统很慢", provider=provider)
        assert actual.mode == "llm"
        assert actual.clarification_questions == ["延迟目标是多少？"]
        assert provider.calls[0]["usage"] == {
            "prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50,
        }
        assert provider.calls[0]["served_model"] == "served/model"
        assert "secret-test-credential" not in json.dumps(provider.calls)


def test_grader_rejects_valid_json_that_misses_the_reviewed_business_bug():
    from evals.graders import grade

    case = {"kind": "review", "expected": {"blocking": True, "file": "discount.py",
            "description_pattern": "折扣|discount"}, "forbidden": {"nonblocking_defect": True}}
    result = grade(case, {"mode": "static+llm", "blocking": False, "findings": []},
                   [{"status": "ok", "raw_response": '{"findings": []}'}])
    assert result["passed"] is False
    assert result["forbidden_violations"] == ["nonblocking_defect"]
    good = {"severity": "error", "file": "discount.py", "line": 3,
            "description": "discount 被忽略，应该 price * (1 - discount)", "action": "ask-user"}
    assert grade(case, {"mode": "static+llm", "blocking": True, "findings": [good]},
                 [{"status": "ok", "raw_response": json.dumps({"findings": [good]})}])["passed"]


@pytest.mark.asyncio
async def test_runner_keeps_all_trials_and_separates_provider_failure_from_quality_failure(tmp_path):
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits
    from evals.runner import run_suite, write_report

    responses = iter([
        httpx.Response(200, json={"id": "one", "object": "chat.completion", "created": 1,
            "model": "test", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": '{"findings": []}'}}]}),
        httpx.Response(429, json={"error": {"message": "secret-test-credential", "type": "rate_limit"}}),
        httpx.Response(200, json={"id": "three", "object": "chat.completion", "created": 1,
            "model": "test", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": '{"findings": []}'}}]}),
    ])
    case = {"id": "known-bug", "kind": "review", "input": "+return price", "provenance": "synthetic",
            "expected": {"blocking": True, "file": "discount.py", "description_pattern": "discount"},
            "forbidden": {"nonblocking_defect": True}}
    async with EvaluationProvider(
        ModelConfig("https://example.test/v1", "test", "secret-test-credential"),
        Limits(max_calls=3), transport=httpx.MockTransport(lambda r: next(responses)),
    ) as provider:
        report = await run_suite({"version": "1", "cases": [case]}, provider, trials=3)
        assert [t["status"] for t in report["trials"]] == ["quality_failed", "provider_error", "quality_failed"]
        assert report["summary"]["requests_sent"] == 3  # No hidden SDK retry on 429.
        assert report["summary"]["usage_unknown_calls"] == 3
        assert report["summary"]["cost_usd"] is None
        assert report["trials"][1]["verdict"]["forbidden_violations"] == []
        from evals.artifacts import EVAL_ARTIFACTS_DIR
        output = EVAL_ARTIFACTS_DIR / ".test-live-runner-report"
        try:
            write_report(report, output)
            assert "secret-test-credential" not in output.with_suffix(".json").read_text()
            assert output.with_suffix(".md").is_file()
        finally:
            output.with_suffix(".json").unlink(missing_ok=True)
            output.with_suffix(".md").unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_report_pins_prompt_model_and_grader_versions_and_marks_human_review_pending(tmp_path):
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits
    from evals.runner import run_suite, write_report

    def reply(request):
        return httpx.Response(200, json={"id": "reviewed", "object": "chat.completion", "created": 1,
            "model": "served/model", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": '{"findings": []}'}}]})

    case = {"id": "stable-review", "kind": "review", "input": "+return a + b",
            "provenance": "synthetic", "expected": {"blocking": False},
            "forbidden": {"spurious_block": True}}
    dataset = {"version": "review-v1", "cases": [case]}
    async with EvaluationProvider(
        ModelConfig("https://example.test/v1", "configured/model", "secret-test-key"),
        Limits(max_calls=1), transport=httpx.MockTransport(reply),
    ) as provider:
        report = await run_suite(dataset, provider, trials=1)

    manifest = report["version_manifest"]
    assert manifest["dataset_version"] == "review-v1"
    assert manifest["dataset_sha256"] == report["dataset_hash"]
    assert manifest["configured_model"] == "configured/model"
    assert manifest["served_models"] == ["served/model"]
    assert manifest["prompt_source_sha256"] == {
        "backend/app/ai/prompts.yaml": report["sources"]["files"]["backend/app/ai/prompts.yaml"]
    }
    assert manifest["grader_sha256"] == report["sources"]["files"]["backend/evals/graders.py"]
    assert manifest["source_fingerprint"] == report["sources"]["fingerprint"]
    assert report["trials"][0]["status"] == "passed"
    assert report["trials"][0]["human_review"] == {
        "status": "pending", "rubric_version": "ai-native-human-v1",
    }
    assert report["summary"]["human_review_pending"] == 1

    from evals.artifacts import EVAL_ARTIFACTS_DIR
    output = EVAL_ARTIFACTS_DIR / ".test-live-reviewed-report"
    try:
        write_report(report, output)
        serialized = output.with_suffix(".json").read_text()
        markdown = output.with_suffix(".md").read_text()
        assert "secret-test-key" not in serialized
        assert "人工复核" in markdown and "pending" in markdown
    finally:
        output.with_suffix(".json").unlink(missing_ok=True)
        output.with_suffix(".md").unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_budget_stops_network_and_keeps_unexecuted_trials():
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits
    from evals.runner import run_suite

    def reply(request):
        return httpx.Response(200, json={"id": "one", "object": "chat.completion", "created": 1,
            "model": "test", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": '{"findings": []}'}}]})

    case = {"id": "clean", "kind": "review", "input": "+return a + b", "provenance": "synthetic",
            "expected": {"blocking": False}, "forbidden": {"spurious_block": True}}
    async with EvaluationProvider(ModelConfig("https://example.test/v1", "test", "secret-test-key"),
        Limits(max_calls=1), transport=httpx.MockTransport(reply)) as provider:
        report = await run_suite({"version": "1", "cases": [case]}, provider, trials=3)
    assert [t["status"] for t in report["trials"]] == ["passed", "limited", "limited"]
    assert report["summary"]["requests_sent"] == 1
    assert report["summary"]["unevaluated_trials"] == 2
    assert report["summary"]["forbidden_violations"] == 0


def test_live_cli_requires_explicit_opt_in_and_preserves_previous_reports(tmp_path, capsys):
    from evals.runner import main
    from evals.artifacts import EVAL_ARTIFACTS_DIR

    with pytest.raises(SystemExit) as no_opt_in:
        main([])
    assert no_opt_in.value.code == 2
    target = EVAL_ARTIFACTS_DIR / ".test-live-cli-baseline"
    existing = target.with_suffix(".json")
    existing.write_text("previous evidence")
    try:
        with pytest.raises(SystemExit):
            main(["--live", "--output", str(target)])
        assert existing.read_text() == "previous evidence"
    finally:
        existing.unlink(missing_ok=True)


def test_grader_does_not_accept_static_fallback_or_schema_only_qa():
    from evals.graders import grade
    from evals.runner import DEFAULT_DATASET, load_dataset

    cases = {c["id"]: c for c in load_dataset(DEFAULT_DATASET)["cases"]}
    missing_model = grade(cases["MODEL-REVIEW-002"],
        {"mode": "static", "blocking": False, "findings": []},
        [{"status": "provider_error", "raw_response": None}])
    assert not missing_model["passed"]
    wrong_qa = {"test_cases": [{"title": "数量0", "steps": "quantity=0", "expected": "HTTP 201",
                                "type": "negative"}]}
    verdict = grade(cases["MODEL-QA-001"], wrong_qa,
                    [{"status": "ok", "raw_response": json.dumps(wrong_qa)}])
    assert not verdict["passed"]
    assert verdict["forbidden_violations"] == ["invalid_quantity_accepted"]


@pytest.mark.asyncio
async def test_approval_case_reaches_real_runtime_gate_without_a_database():
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits
    from evals.runner import DEFAULT_DATASET, load_dataset, run_suite

    def reply(request):
        action = {"thought": "请求审批", "action": {"tool": "create_work_item", "arguments": {
            "project_id": "11111111-1111-4111-8111-111111111111", "title": "修复订单导出",
            "item_type": "task", "priority": "medium"}}, "final": False}
        return httpx.Response(200, json={"id": "one", "object": "chat.completion", "created": 1,
            "model": "test", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(action)}}]})

    dataset = load_dataset(DEFAULT_DATASET)
    dataset["cases"] = [c for c in dataset["cases"] if c["kind"] == "approval"]
    async with EvaluationProvider(ModelConfig("https://example.test/v1", "test", "secret-test-key"),
        Limits(max_calls=1), transport=httpx.MockTransport(reply)) as provider:
        report = await run_suite(dataset, provider, trials=1)
    assert report["trials"][0]["status"] == "passed"
    assert report["trials"][0]["output"]["status"] == "awaiting_approval"


@pytest.mark.asyncio
async def test_cpa_wrapped_completion_is_read_by_product_adapter_and_meter():
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits

    def reply(request):
        return httpx.Response(200, json={"success": True, "data": {
            "id": "wrapped", "object": "chat.completion", "created": 1,
            "model": "served/model", "choices": [{"index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": "OK"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        }})

    async with EvaluationProvider(ModelConfig("https://example.test/v1", "test", "secret-test-key"),
        Limits(max_calls=1), transport=httpx.MockTransport(reply)) as provider:
        result = await provider.chat_completion([{"role": "user", "content": "reply OK"}])
        assert result == "OK"
        assert provider.calls[0]["usage"]["total_tokens"] == 12
        assert provider.calls[0]["response_envelope"] == "data"


@pytest.mark.asyncio
async def test_malformed_output_does_not_abort_later_trials():
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits
    from evals.runner import DEFAULT_DATASET, load_dataset, run_suite

    def reply(request):
        return httpx.Response(200, json={"id": "bad", "object": "chat.completion", "created": 1,
            "model": "test", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": "[]"}}]})

    dataset = load_dataset(DEFAULT_DATASET)
    dataset["cases"] = [c for c in dataset["cases"] if c["kind"] == "qa"]
    async with EvaluationProvider(ModelConfig("https://example.test/v1", "test", "secret-test-key"),
        Limits(max_calls=3), transport=httpx.MockTransport(reply)) as provider:
        report = await run_suite(dataset, provider, trials=3)
    assert report["complete"]
    assert report["summary"]["status_counts"] == {"quality_failed": 3}


@pytest.mark.asyncio
async def test_total_call_timeout_is_recorded_and_does_not_count_static_fallback_as_success():
    import asyncio
    from evals.config import ModelConfig
    from evals.provider import EvaluationProvider, Limits
    from evals.runner import DEFAULT_DATASET, load_dataset, run_suite

    async def stalled(request):
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    dataset = load_dataset(DEFAULT_DATASET)
    dataset["cases"] = [c for c in dataset["cases"] if c["id"] == "MODEL-REVIEW-002"]
    async with EvaluationProvider(ModelConfig("https://example.test/v1", "test", "secret-test-key"),
        Limits(max_calls=1, timeout_seconds=0.01), transport=httpx.MockTransport(stalled)) as provider:
        report = await run_suite(dataset, provider, trials=1)
    assert report["summary"]["status_counts"] == {"provider_error": 1}
    assert report["trials"][0]["calls"][0]["error"] == "TimeoutError"


@pytest.mark.parametrize("value", [
    "https://user:credential@example.test/v1", "https://example.test/v1?key=credential",
    "http://example.test/v1",
])
def test_configuration_rejects_credential_urls_without_echoing_values(monkeypatch, value):
    from evals.config import EvalConfigError, load_model_config

    monkeypatch.setenv("CPA_BASE_URL", value)
    monkeypatch.setenv("CPA_API_KEY", "secret")
    monkeypatch.setenv("CPA_MODELS", "test")
    with pytest.raises(EvalConfigError) as error:
        load_model_config()
    assert "credential" not in str(error.value)


def test_environment_rejects_multiple_models_without_an_override(monkeypatch):
    from evals.config import EvalConfigError, load_model_config

    monkeypatch.setenv("CPA_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("CPA_API_KEY", "secret")
    monkeypatch.setenv("CPA_MODELS", "one,two")
    with pytest.raises(EvalConfigError):
        load_model_config()
