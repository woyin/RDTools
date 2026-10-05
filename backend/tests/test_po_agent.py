"""PO Agent tests (A10, R26, R6-F01)."""

import asyncio
import json

import pytest

from app.ai.agents.po_agent import (
    INVALID_PO_RESPONSE_CODE,
    PODraft,
    analyze_requirement,
)
from app.ai.providers.base import AIEmptyResponseError, AIInvalidResponseError
from app.ai.status import AiNotConfiguredError

_VALID_PAYLOAD = {
    "intent_summary": "按标签导出匹配事项",
    "scope": ["导出所有匹配事项"],
    "non_goals": ["不发送邮件"],
    "clarification_questions": ["支持哪些标签语法？"],
    "executable_specs": [
        {
            "given_clause": "已有 10 条带标签事项",
            "when_clause": "按标签导出 CSV",
            "then_clause": "CSV 含全部匹配行",
            "assertion_type": "api_contract",
        },
        {"text": "Given 无匹配事项 when 导出 then 返回空文件与提示"},
        {
            "given_clause": "大量事项",
            "when_clause": "导出",
            "then_clause": "导出接口响应时间低于 2s",
        },
    ],
    "edge_cases": ["标签含逗号"],
}


def _provider_returning(payload) -> type:
    body = payload if isinstance(payload, str) else json.dumps(payload)

    class _Provider:
        async def chat_completion(self, messages, **kwargs):
            return body

    return _Provider


def test_draft_serialization_roundtrip():
    draft = PODraft(
        clarification_questions=["q1"],
        executable_specs=[{"given_clause": "g", "when_clause": "w", "then_clause": "t"}],
        edge_cases=["e1"],
    )
    parsed = json.loads(draft.to_json())
    # R6-F01: there is no heuristic mode; drafts are always model output.
    assert parsed["mode"] == "llm"
    assert parsed["executable_specs"][0]["then_clause"] == "t"
    assert parsed["clarification_questions"] == ["q1"]


@pytest.mark.asyncio
async def test_llm_path_parses_provider_output():
    draft = await analyze_requirement(
        "按标签导出", provider=_provider_returning(_VALID_PAYLOAD)()
    )
    assert draft.mode == "llm"
    assert len(draft.executable_specs) == 3
    assert draft.executable_specs[0]["assertion_type"] == "api_contract"
    assert draft.executable_specs[0]["auto_verifiable"] is False
    assert draft.executable_specs[0]["verification_method"] == "manual"
    assert draft.executable_specs[0]["origin"] == "llm"
    assert draft.intent_summary == "按标签导出匹配事项"
    assert draft.scope == ["导出所有匹配事项"]
    assert draft.non_goals == ["不发送邮件"]
    # free-text GWT entry parsed into clauses
    assert draft.executable_specs[1]["then_clause"].startswith("返回空文件")
    assert draft.edge_cases == ["标签含逗号"]


@pytest.mark.asyncio
async def test_missing_provider_is_an_explicit_error_not_a_template():
    """R6-F01: no provider means no draft — never a heuristic substitute."""
    with pytest.raises(AiNotConfiguredError):
        await analyze_requirement("模糊需求", provider=None)


@pytest.mark.asyncio
async def test_provider_exception_propagates_without_template_fallback():
    """R6-F01 failure path 1/4: model error.

    The original input is untouched and no template draft is produced.
    """

    class BrokenProvider:
        async def chat_completion(self, messages, **kwargs):
            raise RuntimeError("provider down")

    with pytest.raises(RuntimeError, match="provider down"):
        await analyze_requirement("模糊需求", provider=BrokenProvider())


@pytest.mark.asyncio
async def test_provider_timeout_propagates_without_template_fallback():
    """R6-F01 failure path 2/4: timeout. No template draft is produced."""

    class TimeoutProvider:
        async def chat_completion(self, messages, **kwargs):
            raise asyncio.TimeoutError("upstream timed out")

    with pytest.raises(asyncio.TimeoutError):
        await analyze_requirement("模糊需求", provider=TimeoutProvider())


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", ["", "   ", None])
async def test_empty_response_is_an_explicit_error(empty):
    """R6-F01 failure path 3/4: empty answer."""

    draft_payload = empty

    class EmptyProvider:
        async def chat_completion(self, messages, **kwargs):
            return draft_payload

    with pytest.raises(AIEmptyResponseError):
        await analyze_requirement("模糊需求", provider=EmptyProvider())


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["not json at all", '{"title": ', "[1, 2, 3]"])
async def test_unusable_json_is_an_explicit_rejection(raw):
    """R6-F01 failure path 4/4: unusable JSON is rejected, never wrapped."""

    with pytest.raises(AIInvalidResponseError) as excinfo:
        await analyze_requirement("模糊需求", provider=_provider_returning(raw)())
    assert excinfo.value.code == INVALID_PO_RESPONSE_CODE
    assert excinfo.value.message


@pytest.mark.asyncio
async def test_too_few_specs_is_rejected_instead_of_topped_up():
    payload = dict(_VALID_PAYLOAD, executable_specs=_VALID_PAYLOAD["executable_specs"][:2])
    with pytest.raises(AIInvalidResponseError) as excinfo:
        await analyze_requirement("稀疏输出", provider=_provider_returning(payload)())
    assert excinfo.value.code == INVALID_PO_RESPONSE_CODE


@pytest.mark.asyncio
async def test_specs_without_given_and_when_are_not_counted():
    """A bare ``then_clause`` cannot satisfy the structured-spec minimum."""
    payload = dict(
        _VALID_PAYLOAD,
        executable_specs=[{"then_clause": "ok"}, {"then_clause": "ok2"}],
    )
    with pytest.raises(AIInvalidResponseError):
        await analyze_requirement("稀疏输出", provider=_provider_returning(payload)())


@pytest.mark.asyncio
async def test_missing_questions_or_edge_cases_are_rejected():
    no_questions = dict(_VALID_PAYLOAD, clarification_questions=[])
    with pytest.raises(AIInvalidResponseError):
        await analyze_requirement("x", provider=_provider_returning(no_questions)())

    no_edges = dict(_VALID_PAYLOAD, edge_cases=[])
    with pytest.raises(AIInvalidResponseError):
        await analyze_requirement("x", provider=_provider_returning(no_edges)())


def test_heuristic_template_is_gone():
    """R6-F01: the deterministic example template no longer exists."""
    import app.ai.agents.po_agent as module

    assert not hasattr(module, "heuristic_analysis")
