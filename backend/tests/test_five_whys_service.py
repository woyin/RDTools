"""Unit tests for pure five-whys serialization and prompt helpers."""

import uuid

from app.five_whys.service import _build_ai_prompt, enrich_analysis
from app.models.five_whys import (
    AnalysisParticipant,
    AnalysisStatus,
    CorrectiveAction,
    FiveWhysAnalysis,
    WhyStep,
)


class TestBuildAiPrompt:
    def test_prompt_includes_problem_and_ordered_why_chain(self):
        analysis = FiveWhysAnalysis(
            project_id=uuid.uuid4(),
            title="t",
            problem_statement="服务崩溃",
        )
        analysis.why_chain = [
            WhyStep(level=2, question="q2", answer="内存泄漏"),
            WhyStep(level=1, question="q1", answer="未释放连接"),
        ]
        prompt = _build_ai_prompt(analysis)
        assert prompt == (
            "问题: 服务崩溃\n"
            "第1问: 为什么? 回答: 未释放连接\n"
            "第2问: 为什么? 回答: 内存泄漏\n"
        )


class TestEnrichAnalysis:
    def test_serializes_with_none_optional_fields(self):
        analysis = FiveWhysAnalysis(
            project_id=uuid.uuid4(),
            title="Root Cause",
            description=None,
            status=AnalysisStatus.in_progress.value,
            problem_statement="P",
            occurrence_context=None,
            linked_entity_type=None,
            linked_entity_id=None,
            root_cause_category=None,
            root_cause_summary=None,
            ai_summary=None,
        )
        analysis.why_chain = []
        analysis.actions = []
        analysis.participants = []

        data = enrich_analysis(analysis)

        assert data["title"] == "Root Cause"
        assert data["status"] == "in_progress"
        assert data["linked_entity_id"] is None
        assert data["root_cause_category"] is None
        assert data["why_chain"] == []
        assert data["actions"] == []
        assert data["participants"] == []
        # transient object: server defaults are not applied yet
        assert data["created_at"] is None
        assert data["updated_at"] is None

    def test_why_chain_is_sorted_by_level(self):
        analysis = FiveWhysAnalysis(
            project_id=uuid.uuid4(),
            title="t",
            problem_statement="P",
        )
        analysis.why_chain = [
            WhyStep(level=3, question="q3", answer="a3"),
            WhyStep(level=1, question="q1", answer="a1"),
            WhyStep(level=2, question="q2", answer="a2", is_root_cause=True),
        ]
        analysis.actions = [CorrectiveAction(title="fix it")]
        analysis.participants = [AnalysisParticipant(user_id=uuid.uuid4(), role="facilitator")]

        data = enrich_analysis(analysis)

        assert [s["level"] for s in data["why_chain"]] == [1, 2, 3]
        assert data["why_chain"][1]["is_root_cause"] is True
        assert data["actions"][0]["title"] == "fix it"
        assert data["actions"][0]["assignee_id"] is None
        assert data["participants"][0]["role"] == "facilitator"
