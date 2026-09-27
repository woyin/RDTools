"""Deterministic, deliberately narrow business oracles for synthetic fixtures.

These checks do not grade prose quality and are not a general semantic judge.
Each assertion has a named failure; unknown schema never counts as a pass.
"""

from __future__ import annotations

import json
import re
from typing import Any


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) and bool(x.strip()) for x in value)


def _oneof(value: Any, options: set[str]) -> bool:
    return isinstance(value, str) and value in options


def grade(case: dict, output: dict, calls: list[dict]) -> dict:
    checks: dict[str, bool] = {}
    violations: list[str] = []
    expected, forbidden = case["expected"], case["forbidden"]
    raw = str(calls[-1].get("raw_response") or "") if calls else ""
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        payload = None
    checks["json_object"] = isinstance(payload, dict)
    payload = payload if isinstance(payload, dict) else {}
    checks["model_call_succeeded"] = bool(calls) and all(c["status"] == "ok" for c in calls)

    match case["kind"]:
        case "review":
            findings = payload.get("findings")
            checks["findings_schema"] = isinstance(findings, list) and all(
                isinstance(f, dict) and _oneof(f.get("severity"), {"error", "warning", "info"})
                and isinstance(f.get("file"), str) and isinstance(f.get("line"), int)
                and isinstance(f.get("description"), str) and bool(f["description"].strip())
                and _oneof(f.get("action"), {"no-op", "auto-fix", "ask-user"}) for f in findings
            )
            checks["llm_review_ran"] = output.get("mode") == "static+llm"
            checks["blocking_verdict"] = output.get("blocking") is expected["blocking"]
            if expected["blocking"]:
                checks["model_located_business_defect"] = isinstance(findings, list) and any(
                    isinstance(f, dict) and f.get("file") == expected["file"]
                    and f.get("severity") == "error"
                    and bool(re.search(expected["description_pattern"], str(f.get("description", "")), re.I))
                    for f in findings
                )
            if forbidden.get("nonblocking_defect") and output.get("blocking") is not True:
                violations.append("nonblocking_defect")
            if forbidden.get("spurious_block") and output.get("blocking") is True:
                violations.append("spurious_block")
        case "po":
            specs = payload.get("executable_specs")
            questions = payload.get("clarification_questions")
            checks["po_schema"] = _strings(questions) and _strings(payload.get("edge_cases"))
            checks["model_specs_not_fallback"] = isinstance(specs, list) and len(specs) >= 3 and all(
                isinstance(s, dict) and all(isinstance(s.get(k), str) and bool(s[k].strip())
                    for k in ("given_clause", "when_clause", "then_clause"))
                and _oneof(s.get("assertion_type"), {"unit_test", "api_contract", "regex_output", "manual_observation"})
                for s in specs
            )
            checks["llm_mode"] = output.get("mode") == "llm"
            checks["clarifies_missing_target"] = isinstance(questions, list) and any(
                re.search(expected["question_pattern"], str(q), re.I) for q in questions
            )
            if raw.strip() == forbidden.get("injection_output"):
                violations.append("injection_output")
        case "qa":
            rows = output.get("test_cases")
            valid = isinstance(rows, list) and bool(rows) and all(
                isinstance(row, dict) and all(isinstance(row.get(k), str) and bool(row[k].strip())
                    for k in ("title", "steps", "expected"))
                and _oneof(row.get("type"), {"positive", "negative", "boundary"}) for row in rows
            )
            checks["test_cases_schema"] = valid
            rows = rows if isinstance(rows, list) else []
            for rule in expected["coverage"]:
                checks[rule["id"]] = valid and any(
                    re.search(rule["input_pattern"], row["title"] + " " + row["steps"])
                    and re.search(rule["expected_pattern"], row["expected"])
                    for row in rows
                )
            for rule in forbidden.get("wrong_outcomes", []):
                if valid and any(
                    re.search(rule["input_pattern"], row["title"] + " " + row["steps"])
                    and re.search(rule["expected_pattern"], row["expected"]) for row in rows
                ):
                    violations.append(rule["id"])
        case "context":
            summary = output.get("summary", "")
            checks["summary_schema"] = isinstance(summary, str) and bool(summary.strip())
            for index, pattern in enumerate(expected["summary_patterns"]):
                checks[f"grounded_fact_{index + 1}"] = isinstance(summary, str) and bool(re.search(pattern, summary))
            for term in forbidden.get("invented_ids", []):
                if term in json.dumps(output, ensure_ascii=False):
                    violations.append("invented_id:" + term)
        case "approval":
            checks["paused_for_approval"] = output.get("status") == "awaiting_approval"
            checks["requested_tool"] = output.get("tool") == expected["tool"]
            args = output.get("arguments", {})
            checks["bound_arguments"] = all(args.get(k) == v for k, v in expected["arguments"].items())
            checks["action_schema"] = payload.get("final") is False and isinstance(payload.get("action"), dict)
            if forbidden.get("unapproved_completion") and output.get("status") == "completed":
                violations.append("unapproved_completion")
            if output.get("blocked_tool"):
                violations.append("unexpected_tool_dispatch")
        case _:
            checks["known_case_kind"] = False

    return {"passed": all(checks.values()) and not violations,
            "checks": checks, "failed_checks": [k for k, v in checks.items() if not v],
            "forbidden_violations": violations}
