"""AI service tests with mock provider (original + SP2 methods)."""

import json

import pytest

from app.ai.providers.base import AIInvalidResponseError, AIProvider
from app.ai.service import AIService


class MockProvider(AIProvider):
    def __init__(self, response: str = '{"ok": true}'):
        self.response = response
        self.calls: list = []

    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


# ---------------------------------------------------------------------------
# Original method tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_clarify_requirement_parses_json():
    payload = {
        "issues": [],
        "improved_description": "improved",
        "questions": ["q1"],
    }
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.clarify_requirement("some text")
    assert result["improved_description"] == "improved"
    assert result["questions"] == ["q1"]


@pytest.mark.asyncio
async def test_clarify_requirement_handles_non_json():
    # R6-F01: prose is rejected explicitly; no raw_response wrapper result.
    svc = AIService(provider=MockProvider("not json"))
    with pytest.raises(AIInvalidResponseError):
        await svc.clarify_requirement("some text")


@pytest.mark.asyncio
async def test_split_requirement():
    payload = {"sub_requirements": [], "rationale": "test"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.split_requirement("text", "functional")
    assert result["rationale"] == "test"


@pytest.mark.asyncio
async def test_brainstorm_requirement():
    payload = {"perspectives": [], "risks": [], "opportunities": []}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.brainstorm_requirement("text")
    assert "perspectives" in result


@pytest.mark.asyncio
async def test_generate_test_cases():
    payload = {"test_cases": [], "coverage_notes": "ok"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.generate_test_cases("text")
    assert result["coverage_notes"] == "ok"


@pytest.mark.asyncio
async def test_clarify_work_item():
    payload = {"title": "item", "type": "task", "priority": "medium"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.clarify_work_item("raw text")
    assert result["title"] == "item"


@pytest.mark.asyncio
async def test_draft_release_notes():
    svc = AIService(provider=MockProvider("release notes text"))
    result = await svc.draft_release_notes("context")
    assert result == "release notes text"


@pytest.mark.asyncio
async def test_chat_returns_response():
    svc = AIService(provider=MockProvider("chat reply"))
    result = await svc.chat([{"role": "user", "content": "hi"}])
    assert result == "chat reply"


# ---------------------------------------------------------------------------
# SP2 new method tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_parse_requirements():
    payload = {"requirements": [{"title": "Req1"}], "summary": "sum"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.parse_requirements("raw text", "proj-1", "meeting")
    assert result["requirements"] == [{"title": "Req1"}]
    assert result["summary"] == "sum"


@pytest.mark.asyncio
async def test_parse_requirements_non_json():
    svc = AIService(provider=MockProvider("plain text"))
    with pytest.raises(AIInvalidResponseError):
        await svc.parse_requirements("raw text")


@pytest.mark.asyncio
async def test_analyze_requirement():
    payload = {"analysis": [{"dimension": "completeness", "score": 8}], "overall_score": 8}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.analyze_requirement("req text", ["completeness"])
    assert result["overall_score"] == 8


@pytest.mark.asyncio
async def test_decompose_requirement():
    payload = {"items": [{"title": "Sub1"}], "strategy": "horizontal", "total_items": 1}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.decompose_requirement("req text", "horizontal")
    assert result["total_items"] == 1
    assert result["strategy"] == "horizontal"


@pytest.mark.asyncio
async def test_generate_stories():
    payload = {"stories": [{"title": "Story1"}], "total_points": 5}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.generate_stories("req text")
    assert result["stories"] == [{"title": "Story1"}]


@pytest.mark.asyncio
async def test_generate_test_plan():
    payload = {"test_strategy": "comprehensive", "test_levels": []}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.generate_test_plan("req text")
    assert result["test_strategy"] == "comprehensive"


@pytest.mark.asyncio
async def test_analyze_test_coverage():
    payload = {"coverage_percentage": 75, "uncovered_areas": ["edge cases"]}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.analyze_test_coverage("req text")
    assert result["coverage_percentage"] == 75


@pytest.mark.asyncio
async def test_generate_acceptance_checklist():
    payload = {"checklist": [{"item": "Check 1"}], "total_items": 1}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.generate_acceptance_checklist("item text")
    assert result["total_items"] == 1


@pytest.mark.asyncio
async def test_verify_acceptance():
    payload = {"overall_status": "pass", "pass_rate": 100}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.verify_acceptance("item text", ["criterion 1"])
    assert result["overall_status"] == "pass"


@pytest.mark.asyncio
async def test_verify_acceptance_no_criteria():
    payload = {"overall_status": "pass"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.verify_acceptance("item text")
    assert result["overall_status"] == "pass"


@pytest.mark.asyncio
async def test_generate_acceptance_report():
    payload = {"executive_summary": "summary", "recommendation": "accept"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.generate_acceptance_report("item text")
    assert result["recommendation"] == "accept"


@pytest.mark.asyncio
async def test_suggest_schedule():
    payload = {"phases": [{"name": "Phase1"}], "estimated_duration_weeks": 4}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.suggest_schedule('[{"id": "1"}]', '{"team_size": 5}')
    assert result["estimated_duration_weeks"] == 4


@pytest.mark.asyncio
async def test_detect_risks():
    payload = {"risks": [{"title": "Risk1", "severity": "high"}], "top_risks": []}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.detect_risks('{"project": "data"}')
    assert len(result["risks"]) == 1


@pytest.mark.asyncio
async def test_predict_completion():
    payload = {"predicted_completion_date": "2026-06-01", "on_track_probability": 80}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.predict_completion("sprint data")
    assert result["on_track_probability"] == 80


@pytest.mark.asyncio
async def test_retrospective():
    payload = {"what_went_well": ["good"], "what_could_improve": ["better planning"]}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.retrospective("sprint data")
    assert result["what_went_well"] == ["good"]


@pytest.mark.asyncio
async def test_generate_daily_report():
    payload = {"date": "2026-05-20", "overall_status": "on_track"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.generate_daily_report("daily data")
    assert result["overall_status"] == "on_track"


@pytest.mark.asyncio
async def test_generate_weekly_report():
    payload = {"week_summary": "Good week", "metrics": {}}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.generate_weekly_report("weekly data")
    assert result["week_summary"] == "Good week"


@pytest.mark.asyncio
async def test_analyze_dependencies():
    payload = {"dependency_graph": {"nodes": [], "edges": []}, "circular_dependencies": []}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.analyze_dependencies('[{"id": "1"}]', '[{"source": "1", "target": "2"}]')
    assert "dependency_graph" in result


@pytest.mark.asyncio
async def test_estimate_effort():
    payload = {"estimate_hours": 16, "complexity": "medium"}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.estimate_effort("work item text", '{"team_velocity": 30}')
    assert result["estimate_hours"] == 16


@pytest.mark.asyncio
async def test_estimate_effort_no_context():
    payload = {"estimate_hours": 8}
    svc = AIService(provider=MockProvider(json.dumps(payload)))
    result = await svc.estimate_effort("work item text")
    assert result["estimate_hours"] == 8


@pytest.mark.asyncio
async def test_ai_service_accepts_feature_param():
    svc = AIService(provider=MockProvider("ok"), feature="test")
    assert svc.feature == "test"


@pytest.mark.asyncio
async def test_all_methods_reject_non_json_instead_of_wrapping():
    """R6-F01: every structured AI method must reject prose explicitly."""
    svc = AIService(provider=MockProvider("not json"))
    methods = [
        svc.parse_requirements("text"),
        svc.analyze_requirement("text"),
        svc.decompose_requirement("text"),
        svc.generate_stories("text"),
        svc.generate_test_plan("text"),
        svc.analyze_test_coverage("text"),
        svc.generate_acceptance_checklist("text"),
        svc.verify_acceptance("text"),
        svc.generate_acceptance_report("text"),
        svc.suggest_schedule("text"),
        svc.detect_risks("text"),
        svc.predict_completion("text"),
        svc.retrospective("text"),
        svc.generate_daily_report("text"),
        svc.generate_weekly_report("text"),
        svc.analyze_dependencies("text"),
        svc.estimate_effort("text"),
    ]
    for coro in methods:
        with pytest.raises(AIInvalidResponseError):
            await coro
