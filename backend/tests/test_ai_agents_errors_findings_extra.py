"""Extra unit tests for ``app.ai.agents.errors`` and ``app.ai.agents.findings``.

Pure-function coverage: exception classification branches and every
``parse_findings_json`` fallback. No network / DB / subprocess involved.
"""

from __future__ import annotations

import pytest

from app.ai.agents.errors import (
    LLM_UNAVAILABLE,
    PROVIDER_AUTH,
    SANDBOX_CLONE_FAILED,
    UNKNOWN,
    AgentError,
    agent_error_message,
    classify_exception,
)
from app.ai.agents.findings import (
    FINDINGS_SCHEMA_INSTRUCTIONS,
    Finding,
    _unparseable_finding,
    parse_findings_json,
)

# ---------------------------------------------------------------------------
# errors.classify_exception
# ---------------------------------------------------------------------------


def test_classify_passthrough_agent_error():
    original = AgentError(SANDBOX_CLONE_FAILED, "克隆失败")
    assert classify_exception(original) is original


@pytest.mark.parametrize(
    "exc",
    [
        Exception("Incorrect API key provided"),
        Exception("Error code: 401 - {'error': 'unauthorized'}"),
        RuntimeError("authentication failed for tenant"),
    ],
)
def test_classify_provider_auth(exc):
    classified = classify_exception(exc)
    assert classified.code == PROVIDER_AUTH
    assert "鉴权" in classified.user_message
    assert classified.__cause__ is exc


@pytest.mark.parametrize(
    "exc",
    [
        Exception("Rate limit reached for model"),
        Exception("Error code: 429 too many requests"),
        Exception("request timeout while waiting"),
        ConnectionError("connection reset by peer"),
        Exception("upstream returned 503"),
        Exception("internal error 500 from gateway"),
        Exception("service unavailable right now"),
    ],
)
def test_classify_llm_unavailable(exc):
    classified = classify_exception(exc)
    assert classified.code == LLM_UNAVAILABLE
    assert "不可用" in classified.user_message
    assert classified.__cause__ is exc


def test_classify_unknown_fallback():
    exc = ValueError("something totally different")
    classified = classify_exception(exc)
    assert classified.code == UNKNOWN
    assert "something totally different" in classified.user_message
    assert classified.__cause__ is exc


def test_agent_error_message_convenience():
    msg = agent_error_message(Exception("bad api key"))
    assert msg == classify_exception(Exception("bad api key")).user_message


def test_agent_error_without_cause():
    err = AgentError(UNKNOWN, "出错了")
    assert err.code == UNKNOWN
    assert str(err) == "出错了"
    assert err.__cause__ is None


# ---------------------------------------------------------------------------
# findings.parse_findings_json
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["", "   \n\t "])
def test_parse_empty_returns_empty_list(raw):
    assert parse_findings_json(raw) == []


def test_parse_plain_object_with_findings():
    raw = (
        '{"findings": [{"severity": "error", "file": "a.py", "line": 3,'
        ' "description": "bug", "action": "auto-fix"}]}'
    )
    findings = parse_findings_json(raw)
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "error"
    assert f.file == "a.py"
    assert f.line == 3
    assert f.action == "auto-fix"
    assert f.source == "agent"  # always normalized to agent


def test_parse_fenced_json_block():
    raw = '```json\n{"findings": [{"severity": "info", "file": "x", "description": "d"}]}\n```'
    findings = parse_findings_json(raw)
    assert len(findings) == 1
    assert findings[0].severity == "info"
    assert findings[0].line == 0  # defaults
    assert findings[0].action == "ask-user"


def test_parse_fence_without_language_tag():
    raw = '```\n{"findings": []}\n```'
    assert parse_findings_json(raw) == []


def test_parse_prose_around_json():
    raw = '审查结果如下：{"findings": [{"severity": "warning", "file": "b.py", "description": "w"}]} 完毕'
    findings = parse_findings_json(raw)
    assert len(findings) == 1
    assert findings[0].severity == "warning"


def test_parse_top_level_list():
    raw = '[{"severity": "info", "file": "c.py", "description": "d"}]'
    findings = parse_findings_json(raw)
    assert len(findings) == 1
    assert findings[0].file == "c.py"


def test_parse_dict_without_findings_key_returns_empty():
    assert parse_findings_json('{"other": 1}') == []


def test_parse_findings_not_a_list_returns_empty():
    assert parse_findings_json('{"findings": "oops"}') == []


def test_parse_skips_non_dict_items():
    raw = '{"findings": [1, "x", null]}'
    assert parse_findings_json(raw) == []


def test_parse_skips_malformed_items():
    raw = (
        '{"findings": ['
        '{"severity": "info", "file": "ok.py", "description": "fine"},'
        '{"severity": "info", "file": "bad-line.py", "line": "abc", "description": "x"},'
        '{"severity": "not-a-real-severity", "file": "bad-sev.py", "description": "x"}'
        "]}"
    )
    findings = parse_findings_json(raw)
    assert len(findings) == 1
    assert findings[0].file == "ok.py"


def test_parse_line_none_defaults_to_zero():
    raw = '{"findings": [{"severity": "info", "file": "n.py", "line": null, "description": "d"}]}'
    findings = parse_findings_json(raw)
    assert findings[0].line == 0


def test_parse_unparseable_with_braces_fails_open():
    findings = parse_findings_json('text {"findings": [broken} text')
    assert len(findings) == 1
    assert findings[0].severity == "info"
    assert findings[0].action == "ask-user"
    assert "无法解析" in findings[0].description


def test_parse_no_json_object_fails_open():
    findings = parse_findings_json("完全没有 JSON 的输出")
    assert len(findings) == 1
    assert findings[0] == _unparseable_finding()


def test_unparseable_finding_shape():
    f = _unparseable_finding()
    assert isinstance(f, Finding)
    assert f.source == "agent"
    assert f.file == ""
    assert f.line == 0


def test_schema_instructions_mention_json_contract():
    assert '"findings"' in FINDINGS_SCHEMA_INSTRUCTIONS
    assert "no-op" in FINDINGS_SCHEMA_INSTRUCTIONS
