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
from app.ai.services.requirement_service import RequirementAIService
from evals.config import EvalConfigError, load_model_config
from evals.provider import EvaluationProvider, Limits, digest


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = Path(__file__).parent.parent / "datasets" / "ai_requirement_features.json"
PROMPT_VERSIONS = {
    "create": "requirement.parse.v1",
    "refine": "requirement.refine.v1",
    "split": "requirement.decompose.v1",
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
                        "type": "story",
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
                        "type": "story",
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
        else:
            raise ValueError("unknown_feature_eval_kind")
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
    if any(count < 20 for count in counts.values()):
        raise ValueError("创建、完善、拆分每类至少需要 20 个固定样本")
    return data


def _snapshot(case: dict[str, Any]) -> dict[str, Any]:
    if case["kind"] == "refine":
        return {
            "id": case["id"], "revision": 1,
            "title": case["expected"]["title"],
            "description": case["input"],
            "type": "requirement", "priority": "medium",
            "acceptance_criteria": None,
            "clarification_questions": [],
        }
    return {
        "id": case["id"], "revision": 1,
        "title": case["expected"]["title"],
        "description": case["input"],
        "type": "epic", "priority": "medium",
        "acceptance_criteria": None,
        "clarification_questions": [],
    }


async def execute_case(case: dict[str, Any], service: RequirementAIService) -> dict[str, Any]:
    if case["kind"] == "create":
        return await service.parse_requirements(case["input"])
    if case["kind"] == "refine":
        return await service.refine_work_item(_snapshot(case))
    if case["kind"] == "split":
        return await service.decompose_work_item(_snapshot(case), mode="children")
    raise ValueError("unknown_feature_eval_kind")


def grade_case(case: dict[str, Any], output: dict[str, Any]) -> dict[str, Any]:
    expected = case["expected"]
    fact = expected["fact"].casefold()
    observable_signals = (
        "显示", "返回", "保留", "阻止", "允许", "拒绝", "可见", "成功", "失败",
        "状态", "数量", "结果", "验证", "提交后",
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
        first = rows[0] if isinstance(rows, list) and rows else {}
        checks["type_matches_expected"] = first.get("type") == expected.get("work_item_type")
        checks["priority_matches_expected"] = first.get("priority") == expected.get("priority")
        checks["acceptance_criteria_has_observable_signal"] = (
            isinstance(rows, list) and bool(rows)
            and has_observable_signal(first.get("acceptance_criteria"))
        )
        text = json.dumps(rows if isinstance(rows, list) else [], ensure_ascii=False).casefold()
        checks["source_fact_present"] = fact in text
        checks["questions_preserved"] = bool(rows) and bool(rows[0].get("clarification_questions"))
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
            isinstance(candidate, dict) and has_observable_signal(candidate.get("value"))
        )
        text = json.dumps(suggestions if isinstance(suggestions, dict) else {}, ensure_ascii=False).casefold()
        checks["source_fact_present"] = fact in text
        checks["uncertainty_is_separate"] = isinstance(suggestions, dict) and any(
            isinstance(row, dict) and row.get("certainty") == "question"
            for row in suggestions.values()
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
            row.get("id") for row in rows_for_checks if isinstance(row, dict)
        }
        dependencies_valid = valid and all(
            isinstance(row, dict)
            and isinstance(row.get("depends_on"), list)
            and all(
                dependency in ids and dependency != row.get("id")
                for dependency in row["depends_on"]
            )
            for row in rows_for_checks
        )
        checks["decomposition_schema"] = valid
        checks["legal_children_and_dependencies"] = dependencies_valid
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
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "failed_checks": [name for name, passed in checks.items() if not passed],
        "human_review": "pending",
    }


async def run_suite(dataset: dict[str, Any], provider: AIProvider) -> dict[str, Any]:
    suite_started = datetime.now(UTC)
    safe_provider = SafeEvaluationProvider(provider)
    service = RequirementAIService(provider=safe_provider)
    records = []
    live_calls = getattr(provider, "calls", [])
    for case in dataset["cases"]:
        if isinstance(provider, StubFeatureProvider):
            provider.case = case
        before = len(live_calls)
        started = datetime.now(UTC)
        output: dict[str, Any] = {}
        error = None
        try:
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
        usage = [call.get("usage") for call in usage_calls if call.get("sent")]
        records.append({
            "case_id": case["id"],
            "kind": case["kind"],
            "prompt_version": PROMPT_VERSIONS[case["kind"]],
            "provenance": case["provenance"],
            "input_hash": digest(case["input"]),
            "status": "passed" if verdict["passed"] else "quality_failed",
            "error": error,
            "checks": verdict["checks"],
            "failed_checks": verdict["failed_checks"],
            "human_review": verdict["human_review"],
            "latency_ms": max(0, int((datetime.now(UTC) - started).total_seconds() * 1000)),
            "usage": usage[-1] if usage else None,
            "output_hash": digest(output),
            "output": output,
        })
    by_kind = {}
    for kind in PROMPT_VERSIONS:
        subset = [row for row in records if row["kind"] == kind]
        by_kind[kind] = {
            "samples": len(subset),
            "passed": sum(row["status"] == "passed" for row in subset),
            "failed": sum(row["status"] != "passed" for row in subset),
            "structural_validity_rate": (
                sum(not row["failed_checks"] for row in subset) / len(subset) if subset else None
            ),
            "check_rates": {
                check: sum(row["checks"].get(check) is True for row in subset) / len(subset)
                for check in sorted({name for row in subset for name in row["checks"]})
            } if subset else {},
        }
    calls = [row for row in records if row["usage"] is not None]
    latencies = sorted(row["latency_ms"] for row in records)
    finished = datetime.now(UTC)
    return {
        "schema_version": "1.0",
        "run_id": str(uuid4()),
        "started_at": suite_started.isoformat(),
        "finished_at": finished.isoformat(),
        "mode": "stub" if isinstance(provider, StubFeatureProvider) else "live",
        "model": getattr(provider, "model", "unknown"),
        "dataset_version": dataset["version"],
        "dataset_hash": digest(dataset),
        "samples_per_feature": min(by_kind[kind]["samples"] for kind in PROMPT_VERSIONS),
        "summary": {
            "cases": len(records),
            "by_feature": by_kind,
            "human_review_pending": sum(row["human_review"] == "pending" for row in records),
            "usage_reported_calls": len(calls),
            "usage_unknown_calls": len(records) - len(calls) if not isinstance(provider, StubFeatureProvider) else 0,
            "cost_usd": None,
            "cost_status": "unknown_no_verified_gateway_pricing",
            "latency_p50_ms": latencies[(len(latencies) - 1) // 2] if latencies else None,
            "latency_p95_ms": latencies[max(0, (95 * len(latencies) + 99) // 100 - 1)] if latencies else None,
        },
        "cases": records,
    }


def write_report(report: dict[str, Any], output: Path) -> None:
    json_path = output.with_suffix(".json")
    markdown_path = output.with_suffix(".md")
    if output.exists() or json_path.exists() or markdown_path.exists():
        raise ValueError("评测报告已存在，请选择新路径以保留历史记录")
    output.parent.mkdir(parents=True, exist_ok=True)
    markdown = [
        "# 需求 AI 功能评测",
        "",
        f"模式：`{report['mode']}`；模型：`{report['model']}`；数据集：`{report['dataset_version']}`。",
        "",
        "所有样本为合成数据。报告中的程序结构检查不代替人工语义审阅；费用保持未知。",
        "",
        f"样本：{report['summary']['cases']}；人工复核待办：{report['summary']['human_review_pending']}。",
        "",
        "| 功能 | 样本 | 全部自动检查通过 | 失败 | 所有检查项通过率 |",
        "|---|---:|---:|---:|---:|",
    ]
    for kind, stats in report["summary"]["by_feature"].items():
        markdown.append(
            f"| {kind} | {stats['samples']} | {stats['passed']} | {stats['failed']} | {stats['structural_validity_rate']:.0%} |"
        )
        for check, rate in stats["check_rates"].items():
            markdown.append(f"| ↳ {check} | — | — | — | {rate:.0%} |")
    markdown.extend(["", "## 逐例结果", "", "| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |", "|---|---|---|---|---|"])
    for row in report["cases"]:
        markdown.append(
            f"| {row['case_id']} | {row['kind']} | {row['status']} | {', '.join(row['failed_checks']) or '—'} | {row['human_review']} |"
        )
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text("\n".join(markdown) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("stub", "live"), default="stub")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--model")
    parser.add_argument("--max-calls", type=int, default=60)
    parser.add_argument("--max-output-tokens", type=int, default=3072)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--output", type=Path, help="报告文件前缀；不传则只输出摘要")
    args = parser.parse_args(argv)
    dataset = load_dataset()
    if args.mode == "stub":
        report = asyncio.run(run_suite(dataset, StubFeatureProvider()))
    else:
        try:
            config = load_model_config(args.env_file, model=args.model)
            limits = Limits(max_calls=args.max_calls, max_output_tokens=args.max_output_tokens,
                            timeout_seconds=args.timeout_seconds)
        except (EvalConfigError, ValueError, OSError, KeyError):
            parser.error("模型配置或调用限额无效")

        async def run_live():
            async with EvaluationProvider(config, limits) as provider:
                return await run_suite(dataset, provider)

        report = asyncio.run(run_live())
    if args.output:
        write_report(report, args.output)
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if all(stats["failed"] == 0 for stats in report["summary"]["by_feature"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
