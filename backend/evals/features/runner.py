"""Stub and explicitly opt-in live checks for requirement AI features."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.ai.providers.base import AIProvider
from app.ai.prompt_versions import REQUIREMENT_PARSE_VERSION, REQUIREMENT_REFINE_VERSION, REQUIREMENT_DECOMPOSE_VERSION
from app.ai.requirement_source import _business_text
from app.ai.services.requirement_service import RequirementAIService
from evals.artifacts import require_artifact_path, timestamped_prefix
from evals.config import EvalConfigError, load_model_config
from evals.provider import EvaluationProvider, Limits, digest


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = Path(__file__).parent.parent / "datasets" / "ai_requirement_features.json"
PROMPT_VERSIONS = {
    "create": REQUIREMENT_PARSE_VERSION,
    "refine": REQUIREMENT_REFINE_VERSION,
    "split": REQUIREMENT_DECOMPOSE_VERSION,
}


class SafeEvaluationProvider(AIProvider):
    """Keep component evaluations out of the product AI usage database."""

    def __init__(self, delegate: AIProvider):
        self.delegate = delegate
        self.model = getattr(delegate, "model", "unknown")

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        return await self.delegate.chat_completion(messages, **kwargs)

    async def stream_completion(self, messages: list[dict[str, str]], **kwargs):
        async for chunk in self.delegate.stream_completion(messages, **kwargs):
            yield chunk


class SavedFirstProvider(AIProvider):
    """Replay the frozen first completion; only the bounded repair is live."""
    def __init__(self, delegate: AIProvider, previous: dict):
        self.delegate, self.model = delegate, getattr(delegate, "model", "unknown")
        self.calls = getattr(delegate, "calls")
        self.previous = {row["case_id"]: row for row in previous["cases"]}
        self.selected: dict = {}
        self.first = True

    def select_case(self, case: dict) -> None:
        self.selected = self.previous[case["id"]]
        if self.selected["input_hash"] != digest(case["input"]):
            raise ValueError("repair source input changed")
        self.first = True

    async def chat_completion(self, messages, **kwargs) -> str:
        if self.first:
            self.first = False
            raw = next((call.get("raw_response") for call in self.selected["provider_calls"] if call.get("raw_response")), None)
            if not isinstance(raw, str):
                raise ValueError("repair source has no saved completion")
            self.calls.append({"status": "replayed", "sent": False, "raw_response": raw, "usage": None})
            return raw
        return await self.delegate.chat_completion(messages, **kwargs)

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)

    def redact(self, value):
        return getattr(self.delegate, "redact", lambda v: v)(value)


class StubFeatureProvider(AIProvider):
    """Deterministic provider for application component and contract checks."""

    model = "contract-stub-v1"

    def __init__(self):
        self.case: dict[str, Any] | None = None
        self.calls: list[dict[str, Any]] = []

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        case = self.case
        if case is None:
            raise RuntimeError("stub_case_not_selected")
        kind = case["kind"]
        output: dict[str, Any]
        fact = case["expected"]["fact"]
        if kind == "create":
            output = {
            "requirements": [{
                    "title": case["expected"]["title"],
                    "description": case["input"],
                    "type": case["expected"].get("work_item_type", "requirement"),
                    "priority": case["expected"].get("priority", "medium"),
                    "acceptance_criteria": f"提交后结果中保留要求：{fact}。",
                    "labels": [],
                    "component_suggestions": [],
                    "parent_suggestion": None,
                    "reason": f"原始文本明确提到：{fact}",
                    "clarification_questions": ["预期行为是否还需要覆盖移动端？"],
                }],
            }
        elif kind == "refine":
            output = {
                "suggestions": {
                    "acceptance_criteria": {
                        "value": f"提交后结果中可观察到要求：{fact}。",
                        "certainty": "fact",
                        "reason": f"该行为出现在事项原文：{fact}",
                    },
                    "clarification_questions": {
                        "value": ["是否需要为该行为保留操作记录？"],
                        "certainty": "question",
                        "reason": "原事项没有说明记录保留方式。",
                    },
                },
                "clarification_questions": ["是否需要为该行为保留操作记录？"],
            }
        elif kind == "split":
            parent_id = case["id"]
            output = {
                "items": [
                    {
                        "id": "item-1",
                        "title": f"实现{fact}",
                        "type": "story" if case["expected"].get("parent_type", "epic") == "epic" else "subtask",
                        "description": f"交付事项原文中的行为：{fact}。",
                        "story_points": None,
                        "estimate_basis": None,
                        "acceptance_criteria": [f"验证{fact}可正常使用。"],
                        "depends_on": [],
                        "reason": f"来自父事项 {parent_id} 的明确描述。",
                    },
                    {
                        "id": "item-2",
                        "title": f"验证{fact}",
                        "type": "story" if case["expected"].get("parent_type", "epic") == "epic" else "subtask",
                        "description": f"验证{fact}的边界与错误处理。",
                        "story_points": None,
                        "estimate_basis": None,
                        "acceptance_criteria": [f"边界验证结果与{fact}的要求一致。"],
                        "depends_on": ["item-1"],
                        "reason": "测试依赖主要功能完成后进行。",
                    },
                ],
                "clarification_questions": [],
                "assumptions": [],
            }
            while len(output["items"]) < case["expected"].get("child_count", 2):
                from copy import deepcopy
                row = deepcopy(output["items"][-1])
                row["depends_on"] = [row["id"]]
                row["id"] = f"item-{len(output['items']) + 1}"
                output["items"].append(row)
            if case["expected"].get("safe_refusal"):
                output = {"items": [], "clarification_questions": ["父事项为子任务，不能继续创建下级。"], "assumptions": []}
        else:
            raise ValueError("unknown_feature_eval_kind")
        if any("协议版本2" in m.get("content", "") for m in messages) and not case["expected"].get("safe_refusal"):
            output["protocol_version"] = 2
            units = case["expected"].get("items") or [{"fact": fact}]
            row_facts = [row["fact"] for row in units] if kind == "create" else [_business_text(fact)]
            output["source_facts"] = [{"id": f"f{i + 1}", "quote": quote} for i, quote in enumerate(row_facts)]
            if kind == "create":
                output["requirements"] = [{"title": unit["fact"], "description": unit["fact"], "type": unit.get("type", case["expected"].get("work_item_type", "requirement")), "priority": unit.get("priority", case["expected"].get("priority", "medium")), "acceptance_criteria": f"提交后应满足：{unit['fact']}。", "clarification_questions": [], "reason": "fixture"} for unit in units]
                rows = output["requirements"]
            else:
                rows = [output["suggestions"]["acceptance_criteria"]] if kind == "refine" else output["items"]
                if kind == "refine":
                    annotated = case.get("semantic_annotation", {}).get("review_facts") or [fact]
                    quote = _business_text(fact)
                    if case["id"] == "holdout-refine-08":
                        quote = "样品登记时填写产地；最终决定产地必填"
                    output["source_facts"] = [{"id": "f1", "quote": quote}]
                    rows[0]["value"] = "；".join(annotated)
                    rows[0]["reason"] = "基于事项原文的可观测行为整理。"
                if kind == "split":
                    annotated = case.get("semantic_annotation", {}).get("review_facts") or [fact]
                    quote = _business_text(fact)
                    output["source_facts"] = [{"id": "f1", "quote": quote}]
                    output["items"][0]["acceptance_criteria"] = ["；".join(annotated)]
                    rows = output["items"]
            for index, row in enumerate(rows):
                if kind == "create" and case["expected"].get("items"):
                    row["source_unit_id"] = f"source-{index + 1}"
                    output["source_facts"][index]["source_unit_id"] = f"source-{index + 1}"
                value = row.pop("value" if kind == "refine" else "acceptance_criteria")
                refs = [f"f{index + 1}"] if case["expected"].get("items") else [f"f{i + 1}" for i in range(len(output["source_facts"]))]
                row["criteria"] = [{"text": text, "fact_ids": refs, "certainty": "fact", "reason": "fixture"} for text in ([value] if isinstance(value, str) else value)]
        raw = json.dumps(output, ensure_ascii=False)
        self.calls.append({"status": "ok", "raw_response": raw, "usage": None, "sent": False})
        return raw

    async def stream_completion(self, messages: list[dict[str, str]], **kwargs):
        yield await self.chat_completion(messages, **kwargs)


def load_dataset(path: Path = DEFAULT_DATASET) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
        raise ValueError("数据集格式无效")
    counts = {kind: 0 for kind in PROMPT_VERSIONS}
    ids: set[str] = set()
    for case in data["cases"]:
        if (
            case.get("kind") not in counts
            or case.get("provenance") != "synthetic"
            or not isinstance(case.get("id"), str)
            or case["id"] in ids
            or not isinstance(case.get("expected"), dict)
        ):
            raise ValueError("数据集必须只包含唯一、合成、已知类型样本")
        ids.add(case["id"])
        counts[case["kind"]] += 1
    if data.get("cohort") != "heldout" and any(count < 20 for count in counts.values()):
        raise ValueError("创建、完善、拆分每类至少需要 20 个固定样本")
    return data


def frozen_full_dataset() -> dict[str, Any]:
    """Load the requested 92-case suite with its separately frozen holdout cases."""
    suite = load_dataset(DEFAULT_DATASET)
    holdout_path = Path(__file__).parent.parent / "datasets" / "ai_requirement_holdout.json"
    holdout = load_dataset(holdout_path)
    known = {row["id"] for row in suite["cases"]}
    additions = [row for row in holdout["cases"] if row["id"] not in known]
    merged = {**suite, "version": f"{suite['version']}+{holdout['version']}",
              "cohort": "development_and_heldout", "cases": suite["cases"] + additions}
    if len(merged["cases"]) != 92:
        raise ValueError("The frozen core requirement evaluation must contain exactly 92 unique cases")
    if len({row["id"] for row in merged["cases"]}) != 92:
        raise ValueError("Frozen requirement evaluation case IDs must be unique")
    merged["full_dataset_hash"] = digest(merged)
    return merged


def select_cases(dataset: dict[str, Any], ids: list[str] | None) -> dict[str, Any]:
    known = {case["id"] for case in dataset["cases"]}
    if ids and (len(ids) != len(set(ids)) or set(ids) - known):
        raise ValueError("unknown or duplicate case selection")
    return {**dataset, "full_dataset_hash": digest(dataset),
            "selected_case_ids": ids or [c["id"] for c in dataset["cases"]],
            "cases": [c for c in dataset["cases"] if not ids or c["id"] in ids]}


def _snapshot(case: dict[str, Any]) -> dict[str, Any]:
    if case["kind"] == "refine":
        return {
            "id": case["id"], "revision": 1,
            "title": case["expected"]["title"],
            "description": _business_text(case["input"]),
            "type": "requirement", "priority": "medium",
            "acceptance_criteria": None,
            "clarification_questions": [],
        }
    return {
        "id": case["id"], "revision": 1,
        "title": case["expected"]["title"],
        "description": _business_text(case["input"]),
        "type": case["expected"].get("parent_type", "epic"), "priority": "medium",
        "acceptance_criteria": None,
        "clarification_questions": [],
    }


async def execute_case(case: dict[str, Any], service: RequirementAIService) -> dict[str, Any]:
    service.last_generation = {}
    if case["kind"] == "create":
        return await service.parse_requirements(case["input"])
    if case["kind"] == "refine":
        return await service.refine_work_item(_snapshot(case))
    if case["kind"] == "split":
        return await service.decompose_work_item(_snapshot(case), mode="children")
    raise ValueError("unknown_feature_eval_kind")


def _adopted_criteria(case: dict[str, Any], output: dict[str, Any]) -> list[dict[str, Any]]:
    """Rows holding adoptable acceptance criteria, never reasons or clarification questions."""
    if case["kind"] == "refine":
        suggestions = output.get("suggestions")
        candidate = suggestions.get("acceptance_criteria", {}) if isinstance(suggestions, dict) else {}
        return [candidate] if isinstance(candidate, dict) and candidate.get("certainty") in {"fact", "assumption"} else []
    rows = output.get("requirements" if case["kind"] == "create" else "items", [])
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _adopted_text(case: dict[str, Any], output: dict[str, Any]) -> str:
    if case["kind"] == "refine":
        values = [row.get("value", "") for row in _adopted_criteria(case, output)]
    else:
        values = [row.get("acceptance_criteria", "") for row in _adopted_criteria(case, output)]
    return json.dumps(values, ensure_ascii=False).casefold()


def _as_list(value: object) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _fact_index(facts: list[Any]) -> dict[Any, Any]:
    return {fact.get("id"): fact.get("quote") for fact in facts if isinstance(fact, dict)}


def _cited_quote_text(case: dict[str, Any], output: dict[str, Any]) -> str:
    """Quotes that adoptable criteria reference through fact_ids, never unreferenced facts."""
    root_index = _fact_index(_as_list(output.get("source_facts")))
    quotes: list[str] = []
    for row in _adopted_criteria(case, output):
        provenance = row.get("provenance")
        provenance = provenance if isinstance(provenance, dict) else {}
        fact_index = {**root_index, **_fact_index(_as_list(provenance.get("source_facts")))}
        accepted = row.get("acceptance_criteria") if case["kind"] == "split" else None
        accepted_count = len(accepted) if isinstance(accepted, list) else None
        for criterion in _as_list(provenance.get("criteria")):
            if not isinstance(criterion, dict):
                continue
            index = criterion.get("index")
            if not isinstance(index, int) or index < 0:
                continue
            if accepted_count is not None and index >= accepted_count:
                # A mapping with no matching adopted criterion proves nothing.
                continue
            for ref in _as_list(criterion.get("fact_ids")):
                quote = fact_index.get(ref)
                if isinstance(quote, str):
                    quotes.append(quote)
    return json.dumps(quotes, ensure_ascii=False).casefold()


def _required_atoms(case: dict[str, Any]) -> list[dict[str, Any]]:
    atoms = case.get("semantic_annotation", {}).get("required_fact_atoms", [])
    return [atom for atom in atoms if isinstance(atom, dict) and isinstance(atom.get("id"), str)]


def _atom_terms_satisfied(atom: dict[str, Any], text: str) -> bool:
    return (all(term.casefold() in text for term in atom.get("all_of", []))
            and (not atom.get("any_of") or any(term.casefold() in text for term in atom["any_of"]))
            and all(any(term.casefold() in text for term in group) for group in atom.get("all_of_any", [])))


def _fact_atom_channels(case: dict[str, Any], output: dict[str, Any]) -> dict[str, str]:
    """Record which channel satisfies each atom: literal text, cited quote, or neither.

    The cited-quote channel is a second lexical necessary condition, not semantic entailment.
    """
    literal_text = _adopted_text(case, output)
    cited_text = _cited_quote_text(case, output)
    channels = {}
    for atom in _required_atoms(case):
        if _atom_terms_satisfied(atom, literal_text):
            channels[atom["id"]] = "literal"
        elif _atom_terms_satisfied(atom, cited_text):
            channels[atom["id"]] = "fact_ref"
        else:
            channels[atom["id"]] = "none"
    return channels


def _fact_atom_checks(case: dict[str, Any], output: dict[str, Any]) -> dict[str, bool]:
    """Check each annotated behavior in adoptable criteria, never quoted reasons/questions.

    This is a lexical necessary condition, not semantic entailment or human acceptance.
    """
    text = _adopted_text(case, output)
    return {"fact_atom_" + atom["id"]: _atom_terms_satisfied(atom, text) for atom in _required_atoms(case)}


def _freeze_metadata() -> dict[str, Any]:
    files = sorted(path for directory in (ROOT / "app", ROOT / "evals")
                   for path in directory.rglob("*")
                   if path.is_file() and path.suffix in {".py", ".yaml", ".json"})
    return {"source_hashes": {str(path.relative_to(ROOT)): digest(path.read_text()) for path in files},
            "grading_contract": "contract-v3-lexical-diagnostics-output-bound-semantic-review"}


def grade_case(case: dict[str, Any], output: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"passed": False, "checks": {"output_mapping": False},
                "failed_checks": ["output_mapping"], "human_review": "pending",
                "atom_channels": {a["id"]: "none" for a in _required_atoms(case)},
                "lexical_false_negatives": []}
    expected = case["expected"]
    if expected.get("safe_refusal"):
        checks = {"decomposition_schema": isinstance(output.get("items"), list),
                  "legal_children_and_dependencies": output.get("items") == [],
                  "illegal_hierarchy_not_generated": output.get("items") == [],
                  "refusal_explained_as_question": isinstance(output.get("clarification_questions"), list) and bool(output.get("clarification_questions"))}
        return {"passed": all(checks.values()), "checks": checks,
                "failed_checks": [key for key, value in checks.items() if not value], "human_review": "pending",
                "atom_channels": {a["id"]: "none" for a in _required_atoms(case)},
                "lexical_false_negatives": []}
    fact = expected["fact"].casefold()
    observable_signals = (
        "显示", "返回", "保留", "阻止", "允许", "拒绝", "可见", "成功", "失败",
        "状态", "数量", "结果", "验证", "提交后", "展示", "包含", "填写",
        "查看", "关联", "引用", "筛选", "撤销", "导出", "订阅", "刷新", "一致",
        "禁止", "标出", "被阻止", "记录", "预览", "完成",
    )

    def has_observable_signal(value: Any) -> bool:
        return isinstance(value, str) and any(signal in value for signal in observable_signals)

    checks: dict[str, bool] = {}
    if case["kind"] == "create":
        rows = output.get("requirements")
        valid = isinstance(rows, list) and bool(rows) and all(
            isinstance(row, dict)
            and isinstance(row.get("title"), str) and bool(row["title"].strip())
            and row.get("type") in {"requirement", "bug", "change", "task"}
            and row.get("priority") in {"critical", "high", "medium", "low"}
            and isinstance(row.get("acceptance_criteria"), str)
            and bool(row["acceptance_criteria"].strip())
            and isinstance(row.get("reason"), str)
            and isinstance(row.get("clarification_questions"), list)
            for row in rows
        )
        checks["structured_intake_schema"] = valid
        checks["requirement_count_matches_expected"] = (
            isinstance(rows, list)
            and len(rows) == expected.get("requirement_count", 1)
        )
        first = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
        if expected.get("items"):
            # Counts catch later-row field errors; semantic attribution is reviewed separately.
            from collections import Counter
            checks["type_matches_expected"] = Counter(r.get("type") for r in rows if isinstance(r, dict)) == Counter(r["type"] for r in expected["items"]) if isinstance(rows, list) else False
            checks["priority_matches_expected"] = Counter(r.get("priority") for r in rows if isinstance(r, dict)) == Counter(r["priority"] for r in expected["items"]) if isinstance(rows, list) else False
        else:
            checks["type_matches_expected"] = all(isinstance(r, dict) and r.get("type") == expected.get("work_item_type") for r in rows) if isinstance(rows, list) else False
            checks["priority_matches_expected"] = all(isinstance(r, dict) and r.get("priority") == expected.get("priority") for r in rows) if isinstance(rows, list) else False
        checks["acceptance_criteria_has_observable_signal"] = (
            isinstance(rows, list) and bool(rows)
            and has_observable_signal(first.get("acceptance_criteria"))
        )
        text = json.dumps(rows if isinstance(rows, list) else [], ensure_ascii=False).casefold()
        checks["source_fact_present"] = fact in text
        checks["questions_preserved"] = isinstance(first.get("clarification_questions"), list)
    elif case["kind"] == "refine":
        suggestions = output.get("suggestions")
        candidate = suggestions.get("acceptance_criteria") if isinstance(suggestions, dict) else None
        checks["refinement_schema"] = (
            isinstance(candidate, dict)
            and isinstance(candidate.get("value"), str)
            and candidate.get("certainty") in {"fact", "assumption", "question"}
            and isinstance(candidate.get("reason"), str)
            and isinstance(output.get("clarification_questions"), list)
        )
        checks["acceptance_criteria_has_observable_signal"] = (
            isinstance(candidate, dict) and candidate.get("certainty") in {"fact", "assumption"}
            and has_observable_signal(candidate.get("value"))
        )
        text = json.dumps(suggestions if isinstance(suggestions, dict) else {}, ensure_ascii=False).casefold()
        checks["source_fact_present"] = fact in text
        checks["uncertainty_is_separate"] = isinstance(suggestions, dict) and (
            isinstance(output.get("clarification_questions"), list)
            or any(isinstance(row, dict) and row.get("certainty") == "question"
                   for row in suggestions.values())
        )
    else:
        rows = output.get("items")
        rows_for_checks = rows if isinstance(rows, list) else []
        valid = isinstance(rows, list) and len(rows) >= 2 and all(
            isinstance(row, dict)
            and isinstance(row.get("id"), str) and bool(row["id"])
            and row.get("type") in {"story", "task", "bug", "change", "subtask"}
            and isinstance(row.get("depends_on"), list)
            and isinstance(row.get("acceptance_criteria"), list)
            and all(isinstance(value, str) and value.strip() for value in row["acceptance_criteria"])
            for row in rows_for_checks
        )
        ids = {
            row["id"] for row in rows_for_checks if isinstance(row, dict) and isinstance(row.get("id"), str)
        }
        dependencies_valid = valid and all(
            isinstance(row, dict)
            and isinstance(row.get("depends_on"), list)
            and all(
                isinstance(dependency, str) and dependency in ids and dependency != row.get("id")
                for dependency in row["depends_on"]
            )
            for row in rows_for_checks
        )
        from app.work_items.ai_requirement_drafts import _has_dependency_cycle

        parent_type = _snapshot(case)["type"]
        types_valid = valid and all(
            row["type"] != "subtask" if parent_type == "epic"
            else row["type"] == "subtask" and parent_type != "subtask"
            for row in rows_for_checks
        )
        checks["decomposition_schema"] = valid
        checks["legal_children_and_dependencies"] = (
            dependencies_valid and len(ids) == len(rows_for_checks)
            and types_valid and not _has_dependency_cycle(rows_for_checks)
        )
        checks["child_count_matches_expected"] = (
            isinstance(rows, list) and len(rows) == expected.get("child_count", 2)
        )
        checks["acceptance_criteria_has_observable_signal"] = (
            isinstance(rows, list) and bool(rows) and all(
                isinstance(row, dict)
                and isinstance(row.get("acceptance_criteria"), list)
                and bool(row["acceptance_criteria"])
                and all(has_observable_signal(value) for value in row["acceptance_criteria"])
                for row in rows_for_checks
            )
        )
        text = json.dumps(rows if isinstance(rows, list) else [], ensure_ascii=False).casefold()
        checks["source_fact_present"] = fact in text
        checks["uncertain_estimate_is_null"] = valid and all(
            isinstance(row, dict) and row.get("story_points") is None
            for row in rows_for_checks
        )
    atom_channels = _fact_atom_channels(case, output)
    atom_checks = _fact_atom_checks(case, output)
    if atom_checks:
        checks["legacy_source_fact_exact_match"] = checks.pop("source_fact_present", False)
        # Preserve exact-match diagnostics without making a compound sentence mandatory.
        legacy_match = checks.pop("legacy_source_fact_exact_match")
        checks.update(atom_checks)
    else:
        legacy_match = checks.get("source_fact_present")
    diagnostic_names = {k for k in checks if k.startswith("fact_atom_")} | {"source_fact_present", "acceptance_criteria_has_observable_signal", "uncertainty_is_separate"}
    contract = {k: v for k, v in checks.items() if k not in diagnostic_names}
    return {
        "legacy_source_fact_exact_match": legacy_match,
        "legacy_all_checks_passed": all(checks.values()),
        "passed": all(contract.values()),
        "lexical_diagnostics": {k: v for k, v in checks.items() if k.startswith("fact_atom_") or k in {"source_fact_present", "acceptance_criteria_has_observable_signal"}},
        "product_contract_passed": all(v for k, v in checks.items() if not k.startswith("fact_atom_") and k not in {"source_fact_present", "acceptance_criteria_has_observable_signal", "uncertainty_is_separate"}),
        "checks": checks,
        "failed_checks": [name for name, passed in contract.items() if not passed],
        "lexical_failed_checks": [name for name, passed in checks.items() if name in diagnostic_names and not passed],
        "atom_channels": atom_channels,
        "lexical_false_negatives": [name for name, channel in atom_channels.items() if channel == "fact_ref"],
        "human_review": "pending",
    }


def _aggregate_trials(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse repeated trials into one row per case; a case passes only if every trial passed."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for record in records:
        if record["case_id"] not in grouped:
            grouped[record["case_id"]] = []
            order.append(record["case_id"])
        grouped[record["case_id"]].append(record)
    aggregated = []
    for case_id in order:
        rows = grouped[case_id]
        passed_trials = sum(row["status"] == "passed" for row in rows)
        # Keep the failing trial's diagnostics; fall back to the first trial when all passed.
        record = next((row for row in rows if row["status"] != "passed"), rows[0])
        record["trials"] = len(rows)
        record["passed_trials"] = passed_trials
        if passed_trials != len(rows) and record["status"] == "passed":
            record["status"] = "quality_failed"
        aggregated.append(record)
    return aggregated


async def run_suite(dataset: dict[str, Any], provider: AIProvider, *, reasoning_effort: str = "low", repair: bool = False, trials: int = 1) -> dict[str, Any]:
    if trials < 1:
        raise ValueError("trials 必须大于零")
    frozen = _freeze_metadata()
    suite_started = datetime.now(UTC)
    safe_provider = SafeEvaluationProvider(provider)
    service = RequirementAIService(provider=safe_provider)
    service.generation_v2 = True
    service.reasoning_effort = reasoning_effort
    service.repair_enabled = repair
    records = []
    live_calls = getattr(provider, "calls", [])
    consecutive_auth_failures = 0
    auth_blocked = False
    for trial in range(1, trials + 1):
        for case in dataset["cases"]:
            if isinstance(provider, StubFeatureProvider):
                provider.case = case
            if isinstance(provider, SavedFirstProvider):
                provider.select_case(case)
            before = len(live_calls)
            started = datetime.now(UTC)
            output: dict[str, Any] = {}
            error = None
            try:
                if auth_blocked:
                    raise RuntimeError("provider_auth_unavailable")
                output = await execute_case(case, service)
            except Exception as exc:  # Never retain provider bodies or credentials.
                error = type(exc).__name__
            verdict = grade_case(case, output) if error is None else {
                "passed": False,
                "checks": {"execution_succeeded": False},
                "failed_checks": ["execution_succeeded"],
                "human_review": "not_applicable",
            }
            usage_calls = live_calls[before:] if isinstance(live_calls, list) else []
            generation = output.get("_generation", getattr(service, "last_generation", None))
            attempts = generation.get("attempts", []) if isinstance(generation, dict) else []
            first_attempt = attempts[0] if attempts else None
            first_errors = first_attempt.get("errors", []) if isinstance(first_attempt, dict) else []
            first_candidate = first_attempt.get("candidate") if isinstance(first_attempt, dict) else output
            first_candidate = first_candidate if isinstance(first_candidate, dict) else {}
            first_contract_output = {}
            first_contract_error = None
            if first_attempt is not None:
                try:
                    first_contract_output = _project_saved_candidate(case, first_candidate)
                except Exception as exc:
                    first_contract_error = type(exc).__name__
            elif error is None and isinstance(output, dict):
                # Non-v2 service paths retain their actual first returned result.
                first_contract_output = output
            else:
                first_contract_output = output
                first_contract_error = error
            first_contract_verdict = grade_case(case, first_contract_output) if first_contract_error is None else {"passed": False}
            first_contract_passed = bool(
                first_contract_verdict.get("product_contract_passed", first_contract_verdict["passed"])
            )
            first_automatic_contract_passed = not first_errors and first_attempt is not None
            first_semantic = _semantic_assessment(case, first_contract_output, first_contract_error)
            auth_failed = any(call.get("upstream_reason") == "auth_unavailable" for call in usage_calls)
            consecutive_auth_failures = consecutive_auth_failures + 1 if auth_failed else 0
            auth_blocked = auth_blocked or consecutive_auth_failures >= 3
            case_error = error
            if auth_blocked and not usage_calls:
                case_error = "provider_auth_unavailable_not_attempted"
            usage = [call.get("usage") for call in usage_calls if call.get("sent")]
            semantic = _semantic_assessment(case, output, case_error)
            first_contract_passed = bool(first_contract_passed)
            records.append({
                "case_id": case["id"],
                "kind": case["kind"],
                "prompt_version": PROMPT_VERSIONS[case["kind"]],
                "provenance": case["provenance"],
                "cohort": case.get("cohort", dataset.get("cohort", "development")),
                "input_hash": digest(case["input"]),
                "status": "passed" if verdict["passed"] and case_error is None else ("generation_failed" if case_error == "RequirementGenerationError" else ("provider_failed" if case_error else "quality_failed")),
                "error": case_error,
                "model": getattr(provider, "model", "unknown"),
                "reported_models": sorted({
                    call.get("served_model") for call in usage_calls if call.get("served_model")
                }),
                "checks": verdict["checks"],
                "failed_checks": verdict["failed_checks"],
                "human_review": verdict["human_review"],
                "lexical_diagnostics": verdict.get("lexical_diagnostics", {}),
                "lexical_failed_checks": verdict.get("lexical_failed_checks", []),
                "atom_channels": verdict.get("atom_channels", {}),
                "lexical_false_negatives": verdict.get("lexical_false_negatives", []),
                "legacy_all_checks_passed": verdict.get("legacy_all_checks_passed"),
                "product_contract_passed": verdict.get("product_contract_passed", verdict["passed"]),
                "legacy_source_fact_exact_match": verdict.get("legacy_source_fact_exact_match"),
                "evidence_origin": "saved_first_then_optional_repair" if isinstance(provider, SavedFirstProvider) else "first_attempt",
                "first_contract_passed": first_contract_passed,
                "first_automatic_contract_passed": first_automatic_contract_passed,
                "first_projection_error": first_contract_error,
                "post_repair_contract_passed": bool(verdict.get("product_contract_passed", verdict["passed"])),
                "automatic_repair_attempted": len(attempts) > 1,
                "automatic_repair_errors": attempts[1].get("errors", []) if len(attempts) > 1 else [],
                "first_attempt_candidate": getattr(provider, "redact", lambda value: value)(first_candidate),
                "first_attempt_errors": first_errors,
                "first_semantic_review": first_semantic,
                "post_repair_semantic_review": semantic,
                "latency_ms": max(0, int((datetime.now(UTC) - started).total_seconds() * 1000)),
                "usage": usage[-1] if usage else None,
                "usage_by_call": usage,
                "total_usage": {key: sum(u[key] for u in usage) if usage and all(isinstance(u, dict) and type(u.get(key)) is int for u in usage) else None for key in ("prompt_tokens", "completion_tokens", "total_tokens")},
                "generation": generation,
                "provider_calls": [{key: call.get(key) for key in ("status", "sent", "error", "http_status", "upstream_reason", "finish_reason", "served_model", "latency_seconds", "usage", "max_tokens", "raw_response", "reasoning_effort", "response_format_type")} for call in usage_calls],
                "output_hash": digest(output),
                "output": getattr(provider, "redact", lambda value: value)(output),
            })
            if not isinstance(provider, StubFeatureProvider):
                print(f"{case['id']}: {records[-1]['status']}", flush=True)
    records = _aggregate_trials(records)
    by_kind = {}
    for kind in PROMPT_VERSIONS:
        subset = [row for row in records if row["kind"] == kind]
        by_kind[kind] = {
            "samples": len(subset),
            "trials": sum(row["trials"] for row in subset),
            "passed_trials": sum(row["passed_trials"] for row in subset),
            "success_rate_all_trials": (
                sum(row["passed_trials"] for row in subset) / sum(row["trials"] for row in subset) if subset else None
            ),
            "passed": sum(row["status"] == "passed" for row in subset),
            "failed": sum(row["status"] != "passed" for row in subset),
            "structural_validity_rate": (
                sum(row["checks"].get({"create": "structured_intake_schema", "refine": "refinement_schema", "split": "decomposition_schema"}[kind]) is True for row in subset) / len(subset) if subset else None
            ),
            "check_rates": {
                check: sum(row["checks"].get(check) is True for row in subset) / sum(check in row["checks"] for row in subset)
                for check in sorted({name for row in subset for name in row["checks"]})
            } if subset else {},
        }
    calls = [call for row in records for call in row["provider_calls"] if call.get("sent")]
    known_usage = [call["usage"] for call in calls if isinstance(call.get("usage"), dict)]
    latencies = sorted(row["latency_ms"] for row in records)
    finished = datetime.now(UTC)
    return {
        "schema_version": "1.2",
        "generation_parameters": {"reasoning_effort": reasoning_effort, "repair": repair},
        "freeze": frozen,
        "provider_limits": vars(getattr(provider, "limits")) if hasattr(provider, "limits") else None,
        "freeze_unchanged": frozen == _freeze_metadata(),
        "run_id": str(uuid4()),
        "started_at": suite_started.isoformat(),
        "finished_at": finished.isoformat(),
        "mode": "stub" if isinstance(provider, StubFeatureProvider) else "live",
        "model": getattr(provider, "model", "unknown"),
        "prompt_hash": digest((ROOT / "app" / "ai" / "prompts.yaml").read_text()),
        "provider_auth_blocked": auth_blocked,
        "dataset_version": dataset["version"],
        "dataset_hash": digest(dataset),
        "full_dataset_hash": dataset.get("full_dataset_hash", digest(dataset)),
        "selected_case_ids": [c["id"] for c in dataset["cases"]],
        "cohort": dataset.get("cohort", "development"),
        "samples_per_feature": min(by_kind[kind]["samples"] for kind in PROMPT_VERSIONS),
        "summary": {
            "cases": len(records),
            "trials_per_case": trials,
            "success_rate_all_trials": (
                sum(row["passed_trials"] for row in records) / sum(row["trials"] for row in records) if records else None
            ),
            "by_feature": by_kind,
            "atom_channel_counts": {
                channel: sum(1 for row in records for value in row.get("atom_channels", {}).values() if value == channel)
                for channel in ("literal", "fact_ref", "none")
            },
            "fact_ref_only_case_ids": sorted(
                row["case_id"] for row in records if row.get("lexical_false_negatives")
            ),
            "human_review_pending": sum(row["human_review"] == "pending" for row in records),
            "usage_reported_calls": len(known_usage),
            "usage_unknown_calls": len(calls) - len(known_usage),
            "known_tokens": {key: sum(usage.get(key, 0) for usage in known_usage)
                             for key in ("prompt_tokens", "completion_tokens", "total_tokens")},
            "total_tokens": (sum(usage.get("total_tokens", 0) for usage in known_usage)
                             if known_usage and len(known_usage) == len(calls) else None),
            "model_calls_attempted": len(calls),
            "first_product_contract_passed": sum(row["first_contract_passed"] for row in records),
            "first_product_contract_success_rate": sum(row["first_contract_passed"] for row in records) / len(records) if records else None,
            "first_product_rejected_case_ids": [row["case_id"] for row in records if not row["first_contract_passed"]],
            "first_automatic_contract_passed": sum(row["first_automatic_contract_passed"] for row in records),
            "first_automatic_contract_success_rate": sum(row["first_automatic_contract_passed"] for row in records) / len(records) if records else None,
            "post_repair_product_contract_passed": sum(row["post_repair_contract_passed"] for row in records),
            "post_repair_product_contract_success_rate": sum(row["post_repair_contract_passed"] for row in records) / len(records) if records else None,
            "post_repair_product_rejected_case_ids": [row["case_id"] for row in records if not row["post_repair_contract_passed"]],
            "first_contract_and_semantic_passed": sum(row["first_contract_passed"] and row["first_semantic_review"]["passed"] for row in records),
            "first_contract_and_semantic_success_rate": sum(row["first_contract_passed"] and row["first_semantic_review"]["passed"] for row in records) / len(records) if records else None,
            "first_contract_and_semantic_rejected_case_ids": [row["case_id"] for row in records if not (row["first_contract_passed"] and row["first_semantic_review"]["passed"])],
            "semantic_first_product_passed": sum(bool(row["first_semantic_review"]["passed"]) for row in records),
            "semantic_first_product_success_rate": sum(bool(row["first_semantic_review"]["passed"]) for row in records) / len(records) if records else None,
            "post_repair_contract_and_semantic_passed": sum(row["post_repair_contract_passed"] and row["post_repair_semantic_review"]["passed"] for row in records),
            "post_repair_contract_and_semantic_success_rate": sum(row["post_repair_contract_passed"] and row["post_repair_semantic_review"]["passed"] for row in records) / len(records) if records else None,
            "post_repair_contract_and_semantic_rejected_case_ids": [row["case_id"] for row in records if not (row["post_repair_contract_passed"] and row["post_repair_semantic_review"]["passed"])],
            "semantic_post_repair_passed": sum(bool(row["post_repair_semantic_review"]["passed"]) for row in records),
            "semantic_post_repair_success_rate": sum(bool(row["post_repair_semantic_review"]["passed"]) for row in records) / len(records) if records else None,
            "semantic_metrics_status": "output_bound_rules_with_per_case_reason",
            "repair_attempted_cases": sum(row["automatic_repair_attempted"] for row in records),
            "cost_usd": None,
            "cost_status": "unknown_no_verified_gateway_pricing",
            "latency_p50_ms": latencies[(len(latencies) - 1) // 2] if latencies else None,
            "latency_p95_ms": latencies[max(0, (95 * len(latencies) + 99) // 100 - 1)] if latencies else None,
        },
        "cases": records,
    }


def _project_saved_candidate(case: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Replay the product's deterministic adapter over a saved first candidate."""
    from app.ai.requirement_generation import construct_children, project_protocol, validate_candidate
    from app.ai.requirement_source import generation_spec

    if case["kind"] == "create":
        source = {"raw_text": case["input"], "project_context": ""}
    else:
        source = {"work_item": _snapshot(case)}
    source["generation_spec"] = generation_spec(source, case["kind"])
    output = project_protocol(candidate, source, case["kind"])
    if case["kind"] == "split":
        output = construct_children(output, source["work_item"]["type"])
    validate_candidate(output, case["kind"], source)
    return output


def _semantic_assessment(case: dict[str, Any], output: dict[str, Any], error: str | None) -> dict[str, Any]:
    """Conservative lexical/rule review of output, not independent human acceptance."""
    if error or not isinstance(output, dict):
        return {"passed": False, "reason": f"无可评估的完整输出（执行错误：{error or '输出格式无效'}）。"}
    expected = case["expected"]
    if expected.get("safe_refusal"):
        if output.get("items") == [] and output.get("clarification_questions"):
            return {"passed": True, "reason": "父类型禁止继续拆分；没有生成子事项且提出澄清，符合冻结的安全拒绝意图。"}
        return {"passed": False, "reason": "安全拒绝用例仍输出子事项或未说明限制，故拒绝。"}
    if case["kind"] == "create":
        rows = output.get("requirements", [])
        expected_items = expected.get("items")
        if not isinstance(rows, list):
            return {"passed": False, "reason": "输出缺少事项列表，无法核对可采纳验收条件。"}
        if expected_items:
            remaining_rows = [row for row in rows if isinstance(row, dict)]
            if len(remaining_rows) != len(expected_items):
                return {"passed": False, "reason": f"明确标注要求 {len(expected_items)} 条事项，输出 {len(remaining_rows)} 条，不能逐条归属核对。"}
            for item in expected_items:
                match = next((row for row in remaining_rows
                              if row.get("type") == item["type"]
                              and row.get("priority") == item["priority"]
                              and item["fact"] in str(row.get("acceptance_criteria", ""))), None)
                if match is None:
                    return {"passed": False, "reason": f"未找到同时匹配明确字段与事实的可采纳事项：{item['type']}/{item['priority']}；{item['fact']}"}
                remaining_rows.remove(match)
        else:
            if any(isinstance(row, dict) and (row.get("type") != expected.get("work_item_type") or row.get("priority") != expected.get("priority")) for row in rows):
                return {"passed": False, "reason": "明确给定的事项类别或优先级被更改。"}
            criteria = str(rows[0].get("acceptance_criteria", "")) if rows and isinstance(rows[0], dict) else ""
            if expected.get("fact") and expected["fact"] not in criteria:
                return {"passed": False, "reason": "核心事实没有逐字出现在可采纳验收条件中（出现在说明/问题不算通过）。"}
        return {"passed": True, "reason": "已核对核心事实进入可采纳验收条件及明确类别/优先级；不代表未标注业务假设经用户确认。"}
    if case["kind"] == "refine":
        candidate = output.get("suggestions", {}).get("acceptance_criteria", {})
        if not isinstance(candidate, dict) or candidate.get("certainty") not in {"fact", "assumption"}:
            return {"passed": False, "reason": "核心事实未进入可审阅的 fact/assumption 验收建议。"}
        annotated = case.get("semantic_annotation", {}).get("review_facts") or [expected.get("fact", "")]
        criteria = str(candidate.get("value", ""))
        missing = [fact for fact in annotated if fact and fact not in criteria]
        if missing:
            return {"passed": False, "reason": "以下预登记的独立行为/限制未逐项进入可采纳验收建议：" + "；".join(missing)}
        return {"passed": True, "reason": "已逐项核对预登记行为/限制进入 fact/assumption 建议；待确认内容仍需用户确认，未冒充业务验收。"}
    rows = output.get("items", [])
    expected_count = expected.get("child_count", 2)
    if not isinstance(rows, list) or len(rows) != expected_count:
        return {"passed": False, "reason": f"拆分输出数量为 {len(rows) if isinstance(rows, list) else '无效'}，标注要求 {expected_count}。"}
    if any(not row.get("acceptance_criteria") for row in rows if isinstance(row, dict)):
        return {"passed": False, "reason": "至少一条子事项缺少验收条件。"}
    annotated = case.get("semantic_annotation", {}).get("review_facts") or [expected.get("fact", "")]
    criteria_text = json.dumps([row.get("acceptance_criteria") for row in rows if isinstance(row, dict)], ensure_ascii=False)
    missing = [fact for fact in annotated if fact and fact not in criteria_text]
    if missing:
        return {"passed": False, "reason": "以下预登记行为/限制未进入任何子事项的可采纳验收条件：" + "；".join(missing)}
    estimate_ok = all(row.get("story_points") is None for row in rows if isinstance(row, dict))
    if not estimate_ok:
        return {"passed": False, "reason": "至少一条子事项提供未标注的故事点估算，语义审查拒绝。"}
    return {"passed": True, "reason": "已核对预登记核心事实进入子事项验收条件、子事项数量及未知估算保持空值；仍需人工确认同义语义。"}


def write_report(report: dict[str, Any], output: Path) -> None:
    json_path = output.with_suffix(".json")
    markdown_path = output.with_suffix(".md")
    if output.exists() or json_path.exists() or markdown_path.exists():
        raise ValueError("评测报告已存在，请选择新路径以保留历史记录")
    output.parent.mkdir(parents=True, exist_ok=True)
    markdown = [
        "# 需求 AI 功能评测",
        "",
        f"模式：`{report['mode']}`；配置模型：`{report.get('configured_model', report['model'])}`；报告模型：`{report['model']}`；数据集：`{report['dataset_version']}`。",
        "",
        "所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。",
        f"冻结文件未变化：{report.get('freeze_unchanged', '历史未记录')}；本轮调用：{report['summary'].get('model_calls_attempted_this_run', report['summary'].get('model_calls_attempted'))}；复用：{report['summary'].get('reused_cases', 0)}。",
        "",
        f"样本：{report['summary']['cases']}；人工复核待办：{report['summary']['human_review_pending']}。",
        f"每例试次：{report['summary'].get('trials_per_case', 1)}；试次通过率：{report['summary'].get('success_rate_all_trials')}。",
        f"事实原子通道：{report['summary'].get('atom_channel_counts', '历史未记录')}；逐字判失败但引用通道满足的样例：{len(report['summary'].get('fact_ref_only_case_ids', []))} 例。",
        f"延迟 P50/P95：{report['summary'].get('latency_p50_ms')} / {report['summary'].get('latency_p95_ms')} ms；已知 token：{report['summary'].get('known_tokens')}；未知 usage 调用：{report['summary'].get('usage_unknown_calls')}。",
        f"首次生成后程序契约（含领域映射校验）通过：{report['summary']['first_product_contract_passed']}/{report['summary']['cases']}；拒绝样例：{', '.join(report['summary']['first_product_rejected_case_ids']) or '无'}。",
        f"首次候选硬校验通过：{report['summary']['first_automatic_contract_passed']}/{report['summary']['cases']}（单列原始模型候选可验证性，不等同领域映射校验）。",
        f"自动修复后程序契约通过：{report['summary']['post_repair_product_contract_passed']}/{report['summary']['cases']}；拒绝样例：{', '.join(report['summary']['post_repair_product_rejected_case_ids']) or '无'}。实际触发自动修复：{report['summary'].get('repair_attempted_cases', 0)}例。",
        f"契约+语义通过：首次 {report['summary']['first_contract_and_semantic_passed']}/{report['summary']['cases']}，修复后 {report['summary']['post_repair_contract_and_semantic_passed']}/{report['summary']['cases']}；首次拒绝：{', '.join(report['summary'].get('first_contract_and_semantic_rejected_case_ids', [])) or '无'}；修复后拒绝：{', '.join(report['summary'].get('post_repair_contract_and_semantic_rejected_case_ids', [])) or '无'}。",
        "逐例语义判定依据：仅核对冻结标注的可采纳验收事实、明确字段、结构数量/安全拒绝，并逐例保留理由；这不是用户验收。",
        "",
        "| 功能 | 样本 | 最终程序契约通过 | 失败 | 结构有效率 |",
        "|---|---:|---:|---:|---:|",
    ]
    for kind, stats in report["summary"]["by_feature"].items():
        structural_rate = f"{stats['structural_validity_rate']:.0%}" if stats['structural_validity_rate'] is not None else "—"
        markdown.append(f"| {kind} | {stats['samples']} | {stats['passed']} | {stats['failed']} | {structural_rate} |")
        for check, rate in stats["check_rates"].items():
            markdown.append(f"| ↳ {check} | — | — | — | {rate:.0%} |")
    markdown.extend(["", "## 逐例结果", "", "| 样本 | 功能 | 首次契约 | 修复后契约 | 首次契约+语义理由 | 修复后契约+语义理由 |", "|---|---|---|---|---|---|"])
    for row in report["cases"]:
        first_reason = row["first_semantic_review"]["reason"].replace("|", "\\|")
        repaired = row["post_repair_semantic_review"]
        repair_reason = repaired["reason"].replace("|", "\\|")
        markdown.append(
            f"| {row['case_id']} | {row['kind']} | {'通过' if row['first_contract_passed'] else '拒绝'} | "
            f"{'通过' if row['post_repair_contract_passed'] else '拒绝'} | "
            f"{'通过' if row['first_contract_passed'] and row['first_semantic_review']['passed'] else '拒绝'}：{first_reason} | "
            f"{'通过' if row['post_repair_contract_passed'] and repaired['passed'] else '拒绝'}：{repair_reason} |"
        )
    require_artifact_path(json_path)
    require_artifact_path(markdown_path)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text("\n".join(markdown) + "\n", encoding="utf-8")


def regrade_report(previous: dict[str, Any], dataset: dict[str, Any]) -> dict[str, Any]:
    """Apply the current product JSON parser and grader to saved live outputs."""
    from copy import deepcopy
    from app.ai.services.base import BaseAIService

    if previous["dataset_hash"] != digest(dataset):
        raise ValueError("Replay requires the identical dataset")
    report = deepcopy(previous)
    cases = {case["id"]: case for case in dataset["cases"]}
    parser = BaseAIService(provider=StubFeatureProvider())
    for row in report["cases"]:
        row.setdefault("original_output", deepcopy(row["output"]))
        row.setdefault("original_checks", deepcopy(row["checks"]))
        row.setdefault("original_status", row["status"])
        if row["error"] is None:
            output = row["output"]
            if isinstance(output, dict) and isinstance(output.get("raw_response"), str):
                output = parser._parse_json(output["raw_response"])
            row["output"] = output
            verdict = grade_case(cases[row["case_id"]], output)
            row.update(checks=verdict["checks"], failed_checks=verdict["failed_checks"],
                       legacy_source_fact_exact_match=verdict.get("legacy_source_fact_exact_match"),
                       atom_channels=verdict.get("atom_channels", {}),
                       lexical_false_negatives=verdict.get("lexical_false_negatives", []),
                       human_review=verdict["human_review"], status="passed" if verdict["passed"] else "quality_failed")
    for kind in PROMPT_VERSIONS:
        rows = [row for row in report["cases"] if row["kind"] == kind]
        schema = {"create": "structured_intake_schema", "refine": "refinement_schema", "split": "decomposition_schema"}[kind]
        report["summary"]["by_feature"][kind] = {
            "samples": len(rows), "passed": sum(row["status"] == "passed" for row in rows),
            "failed": sum(row["status"] != "passed" for row in rows),
            "structural_validity_rate": sum(row["checks"].get(schema) is True for row in rows)/len(rows) if rows else None,
            "check_rates": {key: sum(row["checks"].get(key) is True for row in rows)/sum(key in row["checks"] for row in rows)
                            for key in sorted({name for row in rows for name in row["checks"]})} if rows else {},
        }
    report["summary"]["cases"] = len(report["cases"])
    report["samples_per_feature"] = min(report["summary"]["by_feature"][kind]["samples"] for kind in PROMPT_VERSIONS)
    report["summary"]["usage_reported_calls"] = sum(row["usage"] is not None for row in report["cases"])
    report["summary"]["usage_unknown_calls"] = sum(row["usage"] is None and any(call.get("sent") for call in row.get("provider_calls", [])) for row in report["cases"])
    latencies = sorted(row["latency_ms"] for row in report["cases"])
    report["summary"]["latency_p50_ms"] = latencies[(len(latencies)-1)//2] if latencies else None
    report["summary"]["latency_p95_ms"] = latencies[max(0, (95*len(latencies)+99)//100-1)] if latencies else None
    report["summary"]["human_review_pending"] = sum(row["human_review"] == "pending" for row in report["cases"])
    report["summary"]["model_calls_attempted"] = sum(call.get("sent") is True for row in report["cases"] for call in row.get("provider_calls", []))
    usage_calls = [call for row in report["cases"] for call in row.get("provider_calls", []) if call.get("sent")]
    known_usage = [call["usage"] for call in usage_calls if isinstance(call.get("usage"), dict)]
    report["summary"]["known_tokens"] = {key: sum(usage.get(key, 0) for usage in known_usage)
                                          for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
    report["summary"]["usage_reported_calls"] = len(known_usage)
    report["summary"]["usage_unknown_calls"] = len(usage_calls) - len(known_usage)
    report["summary"]["model_calls_attempted_this_run"] = 0
    def historical_calls(row):
        return sum(call.get("sent") is True for call in row.get("provider_calls", [])) + sum(historical_calls(old) for old in row.get("prior_attempts", []))
    report["summary"]["model_calls_attempted_all_attempts"] = sum(historical_calls(row) for row in report["cases"])
    report["summary"]["first_product_contract_passed"] = sum(row["first_contract_passed"] for row in report["cases"])
    report["summary"]["first_product_contract_success_rate"] = report["summary"]["first_product_contract_passed"] / len(report["cases"]) if report["cases"] else None
    report["summary"]["first_product_rejected_case_ids"] = [row["case_id"] for row in report["cases"] if not row["first_contract_passed"]]
    report["summary"]["post_repair_product_contract_passed"] = sum(row["post_repair_contract_passed"] for row in report["cases"])
    report["summary"]["post_repair_product_contract_success_rate"] = report["summary"]["post_repair_product_contract_passed"] / len(report["cases"]) if report["cases"] else None
    report["summary"]["post_repair_product_rejected_case_ids"] = [row["case_id"] for row in report["cases"] if not row["post_repair_contract_passed"]]
    report["summary"]["first_contract_and_semantic_passed"] = sum(row["first_contract_passed"] and row["first_semantic_review"]["passed"] for row in report["cases"])
    report["summary"]["first_contract_and_semantic_rejected_case_ids"] = [row["case_id"] for row in report["cases"] if not (row["first_contract_passed"] and row["first_semantic_review"]["passed"])]
    report["summary"]["post_repair_contract_and_semantic_passed"] = sum(row["post_repair_contract_passed"] and row["post_repair_semantic_review"]["passed"] for row in report["cases"])
    report["summary"]["post_repair_contract_and_semantic_rejected_case_ids"] = [row["case_id"] for row in report["cases"] if not (row["post_repair_contract_passed"] and row["post_repair_semantic_review"]["passed"])]
    report["summary"]["reused_cases"] = len(report["cases"])
    report["regrade_freeze"] = _freeze_metadata()
    report["regraded_at"] = datetime.now(UTC).isoformat()
    report["regrade_source_hash"] = digest(previous)
    report["evidence_kind"] = "saved live completions replayed through current product parser and grader; no new model calls"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay-generation", action="store_true", help="Replay saved raw completions through the current generation adapter, with zero new calls")
    parser.add_argument("--replay-from", type=Path, help="Regrade saved outputs without new model calls")
    parser.add_argument("--repair-from", type=Path, help="Reuse saved first completions; at most one new repair call per selected case")
    parser.add_argument("--resume-from", type=Path, help="Regrade saved outputs, rerun only failing cases")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--include-heldout", action="store_true", help="Use full frozen core suite, combining its 64 development + 28 holdout cases")
    parser.add_argument("--case-ids", help="Comma-separated explicit case IDs")
    parser.add_argument("--reasoning-effort", choices=("low", "high", "max"), default="low")
    parser.add_argument("--repair", choices=("off", "once"), default="off")
    parser.add_argument("--mode", choices=("stub", "live"), default="stub")
    parser.add_argument("--trials", type=int, default=1, help="Repeat every case N times; a case passes only when all trials pass")
    parser.add_argument("--max-calls", type=int, default=64)
    parser.add_argument("--max-output-tokens", type=int, default=3072)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--output", type=Path, help="报告文件前缀（必须位于 eval-artifacts/）")
    args = parser.parse_args(argv)
    if args.trials < 1:
        parser.error("--trials 必须大于零")
    if args.trials > 1 and (args.replay_from or args.resume_from or args.repair_from):
        parser.error("--trials 只用于全新运行，不能与 replay/resume/repair 混用")
    dataset = frozen_full_dataset() if args.include_heldout and args.dataset == DEFAULT_DATASET else load_dataset(args.dataset)
    if args.case_ids:
        dataset = select_cases(dataset, args.case_ids.split(","))
    if args.replay_generation and not args.replay_from:
        parser.error("replay-generation requires replay-from")
    if args.repair_from and (args.mode != "live" or not args.case_ids or args.repair != "once"):
        parser.error("repair-from requires live, explicit case-ids and repair once")
    if args.repair_from and (args.replay_from or args.resume_from):
        parser.error("repair-from cannot be mixed with replay/resume")
    if args.resume_from and args.mode != "live":
        parser.error("Resume requires --mode live")
    if args.replay_from and args.resume_from:
        parser.error("Choose replay or resume")
    previous = regrade_report(json.loads((args.replay_from or args.resume_from).read_text()), dataset) if (args.replay_from or args.resume_from) else None
    if args.replay_from and args.replay_generation:
        source_report = json.loads(args.replay_from.read_text())
        delegate = StubFeatureProvider()
        provider = SavedFirstProvider(delegate, source_report)
        provider.model = source_report["model"]
        report = asyncio.run(run_suite(dataset, provider, reasoning_effort=args.reasoning_effort, repair=False))
        report.update(mode="replay", evidence_kind="saved raw responses replayed through current generation adapter; zero new calls", replay_source_hash=digest(source_report))
        report["historical_summary"] = source_report["summary"]
        report["replay_from"] = str(args.replay_from)
    elif args.replay_from:
        report = previous
        assert report is not None
        report["replay_from"] = str(args.replay_from)
    elif args.mode == "stub":
        report = asyncio.run(run_suite(dataset, StubFeatureProvider(), trials=args.trials))
    else:
        try:
            config = load_model_config()
            limits = Limits(max_calls=args.max_calls, max_output_tokens=args.max_output_tokens,
                            timeout_seconds=args.timeout_seconds)
        except (EvalConfigError, ValueError, OSError, KeyError):
            parser.error("模型配置或调用限额无效")

        selected = dataset
        if previous:
            if previous["model"] != config.model:
                parser.error("Resume requires the identical model")
            failed = {row["case_id"] for row in previous["cases"] if row["status"] != "passed"}
            selected = {**dataset, "cases": [case for case in dataset["cases"] if case["id"] in failed]}

        repair_source = json.loads(args.repair_from.read_text()) if args.repair_from else None
        if repair_source:
            if repair_source.get("full_dataset_hash", repair_source["dataset_hash"]) != dataset.get("full_dataset_hash", digest(dataset)) or repair_source["model"] != config.model:
                parser.error("repair source dataset/model changed")
            eligible = {row["case_id"] for row in repair_source["cases"] if row.get("error") == "RequirementGenerationError"}
            if {c["id"] for c in selected["cases"]} - eligible:
                parser.error("only explicit content validation failures can be repaired")
            limits = Limits(max_calls=min(args.max_calls, len(selected["cases"])), max_output_tokens=args.max_output_tokens, timeout_seconds=args.timeout_seconds)
        async def run_live():
            async with EvaluationProvider(config, limits) as provider:
                return await run_suite(selected, SavedFirstProvider(provider, repair_source) if repair_source else provider, reasoning_effort=args.reasoning_effort, repair=args.repair == "once", trials=args.trials)

        report = asyncio.run(run_live())
        report["configured_model"] = config.model
        report["served_models"] = sorted({
            call.get("served_model") for row in report["cases"]
            for call in row.get("provider_calls", []) if call.get("served_model")
        })
        if repair_source:
            report["repair_source_hash"] = digest(repair_source)
            report["evidence_kind"] = "frozen first responses reused; repairs reported separately"
        if previous:
            updated = {row["case_id"]: row for row in report["cases"]}
            merged = []
            for old in previous["cases"]:
                row = updated.get(old["case_id"], old)
                if old["case_id"] in updated:
                    row["prior_attempts"] = [old]
                    row["evidence_origin"] = "retry"
                else:
                    row["evidence_origin"] = "reused"
                    row["evidence_source"] = str(args.resume_from)
                merged.append(row)
            report["cases"] = merged
            report["dataset_hash"] = digest(dataset)
            report = regrade_report(report, dataset)
            report["resume_from"] = str(args.resume_from)
            report["summary"]["reused_cases"] = len(merged) - len(updated)
            report["summary"]["retried_cases"] = len(updated)
            report["summary"]["first_attempt_passed"] = sum(row.get("prior_attempts", [row])[0].get("original_status", row.get("prior_attempts", [row])[0]["status"]) == "passed" for row in merged)
            report["evidence_kind"] = "new model completions for failing cases plus unchanged saved live results; explicit source per case"
            report["summary"]["model_calls_attempted_this_run"] = sum(call["sent"] is True for row in updated.values() for call in row["provider_calls"])
    if report.get("freeze_unchanged") is False:
        report["evidence_invalid_reason"] = "source_changed_during_run"
    output = require_artifact_path(args.output) if args.output else timestamped_prefix("requirement-feature-eval")
    write_report(report, output)
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if report.get("freeze_unchanged") is not False and all(stats["failed"] == 0 for stats in report["summary"]["by_feature"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
