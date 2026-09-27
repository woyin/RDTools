"""PO Agent tests (A10, R26)."""

import json

import pytest

from app.ai.agents.po_agent import PODraft, analyze_requirement, heuristic_analysis


def test_heuristic_yields_at_least_three_specs_and_questions():
    draft = heuristic_analysis("支持按标签批量导出 CSV")
    assert len(draft.executable_specs) >= 3
    assert all(s["then_clause"] for s in draft.executable_specs)
    assert draft.clarification_questions  # boundary questions present
    assert draft.mode == "heuristic"
    assert all(s["origin"] == "heuristic" for s in draft.executable_specs)
    assert draft.intent_summary == "支持按标签批量导出 CSV"
    assert draft.scope == [] and draft.non_goals == []
    assert draft.edge_cases


def test_heuristic_handles_empty_input():
    draft = heuristic_analysis("")
    assert len(draft.executable_specs) >= 3
    assert any("需求内容为空" in q for q in draft.clarification_questions)


def test_draft_serialization_roundtrip():
    draft = PODraft(
        clarification_questions=["q1"],
        executable_specs=[{"given_clause": "g", "when_clause": "w", "then_clause": "t"}],
        edge_cases=["e1"],
    )
    parsed = json.loads(draft.to_json())
    assert parsed["mode"] == "heuristic"
    assert parsed["executable_specs"][0]["then_clause"] == "t"
    assert parsed["clarification_questions"] == ["q1"]


@pytest.mark.asyncio
async def test_llm_path_parses_provider_output():
    class FakeProvider:
        async def chat_completion(self, messages, **kwargs):
            return json.dumps(
                {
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
                        {
                            "text": "Given 无匹配事项 when 导出 then 返回空文件与提示",
                        },
                        {"then_clause": "导出接口响应时间低于 2s"},
                    ],
                    "edge_cases": ["标签含逗号"],
                }
            )

    draft = await analyze_requirement("按标签导出", provider=FakeProvider())
    assert draft.mode == "llm"
    assert len(draft.executable_specs) >= 3
    assert draft.executable_specs[0]["assertion_type"] == "api_contract"
    assert draft.executable_specs[0]["auto_verifiable"] is False
    assert draft.executable_specs[0]["verification_method"] == "manual"
    assert draft.executable_specs[0]["origin"] == "llm"
    assert draft.intent_summary == "按标签导出匹配事项"
    assert draft.scope == ["导出所有匹配事项"]
    assert draft.non_goals == ["不发送邮件"]
    # free-text GWT entry parsed into clauses
    assert draft.executable_specs[1]["then_clause"].startswith("返回空文件")
    # bare then-clause still valid
    assert draft.executable_specs[2]["then_clause"]
    assert draft.edge_cases == ["标签含逗号"]


@pytest.mark.asyncio
async def test_llm_failure_degrades_to_heuristic():
    class BrokenProvider:
        async def chat_completion(self, messages, **kwargs):
            raise RuntimeError("provider down")

    draft = await analyze_requirement("模糊需求", provider=BrokenProvider())
    assert draft.mode == "heuristic"
    assert len(draft.executable_specs) >= 3


@pytest.mark.asyncio
async def test_llm_sparse_output_is_topped_up():
    class SparseProvider:
        async def chat_completion(self, messages, **kwargs):
            return json.dumps(
                {
                    "clarification_questions": [],
                    "executable_specs": [
                        {"then_clause": "ok"},
                        {"then_clause": "ok2"},
                    ],
                    "edge_cases": [],
                }
            )

    draft = await analyze_requirement("稀疏输出", provider=SparseProvider())
    assert len(draft.executable_specs) >= 3
    assert draft.clarification_questions  # topped up from heuristic
