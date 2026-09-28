"""Unit tests for the Finding parser (ADR-0001 Branch F).

The parser is the boundary between LLM freeform output and the structured
Finding model. It must be robust to surrounding prose, code fences, bare
lists, and total garbage — always failing open to the human with an
info-severity finding rather than silently dropping a broken review.
"""
import pytest

from app.ai.agents.findings import (
    Finding,
    parse_findings_json,
    parse_review_findings_json,
)


class TestParseFindingsJson:
    def test_clean_json(self):
        raw = '''{"findings": [{"severity":"error","file":"a.py","line":3,"description":"bug","action":"ask-user"}]}'''
        result = parse_findings_json(raw)
        assert len(result) == 1
        assert result[0].severity == "error"
        assert result[0].file == "a.py"
        assert result[0].action == "ask-user"
        assert result[0].source == "agent"

    def test_empty_findings_list(self):
        assert parse_findings_json('{"findings": []}') == []

    def test_empty_string(self):
        assert parse_findings_json("") == []

    def test_markdown_fenced(self):
        raw = '''```json
{"findings": [{"severity":"warning","file":"b.ts","line":0,"description":"x","action":"auto-fix"}]}
```'''
        result = parse_findings_json(raw)
        assert len(result) == 1
        assert result[0].severity == "warning"
        assert result[0].action == "auto-fix"

    def test_surrounding_prose(self):
        raw = 'Here is the review:\n{"findings":[{"severity":"info","file":"c.go","line":10,"description":"note","action":"no-op"}]}\nDone.'
        result = parse_findings_json(raw)
        assert len(result) == 1
        assert result[0].severity == "info"

    def test_bare_list_not_dict(self):
        raw = '[{"severity":"error","file":"x","line":1,"description":"y","action":"ask-user"}]'
        result = parse_findings_json(raw)
        assert len(result) == 1
        assert result[0].file == "x"

    def test_garbage_fails_open(self):
        result = parse_findings_json("this is not json at all")
        assert len(result) == 1
        assert result[0].severity == "info"
        assert result[0].action == "ask-user"
        assert "无法解析" in result[0].description

    def test_malformed_item_skipped(self):
        raw = '{"findings": [{"severity":"error","file":"a"}, "not-a-dict", {"severity":"info","file":"","description":"ok"}]}'
        result = parse_findings_json(raw)
        # The string is skipped; the two valid dicts survive.
        assert len(result) == 2
        assert result[1].description == "ok"

    def test_missing_fields_use_defaults(self):
        raw = '{"findings": [{"description": "minimal"}]}'
        result = parse_findings_json(raw)
        assert len(result) == 1
        f = result[0]
        assert f.severity == "info"  # default
        assert f.action == "ask-user"  # default
        assert f.source == "agent"
        assert f.line == 0

    def test_finding_model_serialization(self):
        f = Finding(severity="error", file="a.py", line=5, description="x")
        d = f.model_dump()
        assert d["severity"] == "error"
        assert d["action"] == "ask-user"  # default
        assert d["source"] == "agent"


@pytest.mark.ai_native_review
def test_strict_review_parser_distinguishes_clean_from_incomplete_output():
    assert parse_review_findings_json('{"findings": []}') == ([], True)
    for raw in ("", "   ", '{"other": []}', '{"findings": "none"}'):
        findings, completed = parse_review_findings_json(raw)
        assert findings == []
        assert completed is False


@pytest.mark.ai_native_review
def test_strict_review_parser_rejects_malformed_finding_entry():
    findings, completed = parse_review_findings_json(
        '{"findings": [{"severity": "error", "file": "a.py"}]}'
    )
    assert findings == []
    assert completed is False
