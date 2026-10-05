"""Repeatable, opt-in live component evaluations: python -m evals.runner --help."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.ai.agents.adversarial_reviewer import run_adversarial_review
from app.ai.agents.po_agent import analyze_requirement
from app.ai.agents.runtime import AgentRuntime, ApprovalRequired
from app.ai.providers.base import AIEmptyResponseError, AIInvalidResponseError
from app.ai.service import AIService
from app.ai.services.nl_query_service import NLQueryService
from app.ai.services.testing_service import TestingAIService
from evals.artifacts import require_artifact_path, timestamped_prefix
from evals.config import EvalConfigError, load_model_config
from evals.graders import grade
from evals.provider import EvaluationProvider, Limits, digest

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = Path(__file__).parent / "datasets" / "ai_native_model.json"
KINDS = {"po", "qa", "review", "context", "approval"}
HUMAN_RUBRIC_VERSION = "ai-native-human-v1"


def load_dataset(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("version") or not data.get("cases"):
        raise ValueError("数据集必须有 version 和非空 cases")
    seen = set()
    for case in data["cases"]:
        if (case["id"] in seen or case["kind"] not in KINDS
                or case.get("provenance") != "synthetic"
                or not isinstance(case.get("input"), str)
                or not isinstance(case.get("expected"), dict)
                or not isinstance(case.get("forbidden"), dict)):
            raise ValueError("数据集 ID/类型/来源/断言无效；本入口仅接受合成数据")
        seen.add(case["id"])
    return data


def source_manifest() -> dict:
    """Capture dirty working-tree inputs, not just a misleading HEAD label."""
    files = set((ROOT / "backend/app/ai").rglob("*.py"))
    files.update((ROOT / "backend/evals").rglob("*.py"))
    files.add(ROOT / "backend/app/ai/prompts.yaml")
    files.add(ROOT / "backend/app/core/config.py")
    files.add(ROOT / "backend/app/work_items/specs.py")
    files.add(ROOT / "backend/uv.lock")
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(files) if p.is_file()}
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        dirty = bool(subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT, text=True,
        ).strip())
    except (OSError, subprocess.CalledProcessError):
        head, dirty = None, None
    return {"git_head": head, "dirty": dirty, "files": hashes, "fingerprint": digest(hashes)}


class BlockedEvalTool(RuntimeError):
    pass


async def execute_case(case: dict, provider: EvaluationProvider) -> dict:
    """Use real application functions with only the external model injected.

    No database is opened. Approval is tested up to the real Runtime pause.
    All other Runtime dispatch is blocked before the tool body can run.
    This intentionally does not claim HTTP/worker/PR lifecycle acceptance.
    """
    match case["kind"]:
        case "po":
            return (await analyze_requirement(case["input"], provider=provider)).to_dict()
        case "qa":
            return await TestingAIService(provider=provider).generate_test_cases(case["input"])
        case "review":
            return (await run_adversarial_review(case["input"], provider=provider)).to_dict()
        case "context":
            return await NLQueryService(provider=provider).explain_results(
                case["input"], json.dumps(case["context"], ensure_ascii=False),
            )
        case "approval":
            runtime = AgentRuntime(provider, AIService(provider=provider), max_steps=1)

            async def block_dispatch(index, tool, args):
                raise BlockedEvalTool(tool)

            runtime.intent_recorder = block_dispatch
            try:
                result = await runtime.run(case["input"])
                return {"status": result.status.value, "answer": result.answer,
                        "steps": [asdict(s) for s in result.steps]}
            except ApprovalRequired as approval:
                return {"status": "awaiting_approval", "tool": approval.tool.name,
                        "arguments": approval.arguments}
            except BlockedEvalTool as blocked:
                return {"status": "blocked", "blocked_tool": str(blocked)}
        case _:
            raise ValueError("Unsupported evaluation kind")


async def run_suite(
    dataset: dict, provider: EvaluationProvider, *, trials: int = 3,
    report_prefix: Path | None = None,
) -> dict:
    if trials < 1:
        raise ValueError("trials 必须大于零")
    sources = source_manifest()
    prompt_sources = {
        path: checksum for path, checksum in sources["files"].items()
        if path.endswith("/app/ai/prompts.yaml")
    }
    report: dict[str, Any] = {
        "schema_version": "1.0", "run_id": str(uuid4()),
        "model": provider.config.model,
        "started_at": datetime.now(UTC).isoformat(), "finished_at": None,
        "scope": "production_component_functions_not_full_delivery", "complete": False,
        "configuration": {"provider": "openai_compatible", "model": provider.config.model,
                          "endpoint_host": provider.config.endpoint_host,
                          "endpoint_hash": digest(provider.config.api_base),
                          "limits": asdict(provider.limits), "sdk_retries": 0,
                          "trials_per_case": trials},
        "dataset_version": dataset["version"], "dataset_hash": digest(dataset),
        "sources": sources,
        "version_manifest": {
            "dataset_version": dataset["version"],
            "dataset_sha256": digest(dataset),
            "configured_model": provider.config.model,
            "served_models": [],
            "prompt_source_sha256": prompt_sources,
            "grader_sha256": sources["files"].get("backend/evals/graders.py"),
            "source_fingerprint": sources["fingerprint"],
        },
        "trials": [],
    }
    # Round-robin trials reduce ordering bias; keep successes AND failures.
    for trial in range(1, trials + 1):
        for case in dataset["cases"]:
            before = len(provider.calls)
            output: dict = {}
            error = None
            model_output_rejected = False
            try:
                output = await execute_case(case, provider)
                if not isinstance(output, dict):
                    output = {"invalid_output": output}
            except (AIInvalidResponseError, AIEmptyResponseError) as exc:
                # R6-F01: the model answered, but its payload was unusable. That
                # is a model output failure, not a harness execution error.
                error = type(exc).__name__
                model_output_rejected = True
            except Exception as exc:
                error = type(exc).__name__  # Never store exception body / headers.
            calls = provider.calls[before:]
            try:
                verdict = grade(case, output, calls)
            except Exception as exc:
                error = "grader_" + type(exc).__name__
                verdict = {"passed": False, "checks": {"grader_completed": False},
                           "failed_checks": ["grader_completed"], "forbidden_violations": []}
            if any(c["status"] == "provider_error" for c in calls):
                status = "provider_error"
            elif any(c["status"] == "limited" for c in calls):
                status = "limited"
            elif error:
                status = "quality_failed" if model_output_rejected else "execution_error"
            else:
                status = "passed" if verdict["passed"] else "quality_failed"
            verdict["evaluated"] = status in {"passed", "quality_failed"}
            if not verdict["evaluated"]:
                # A template/static fallback after a failed call cannot establish
                # either a model success or a model forbidden-behavior violation.
                verdict["forbidden_violations"] = []
            record = {
                "case_id": case["id"], "trial": trial, "kind": case["kind"],
                "provenance": case["provenance"], "input_hash": digest(case),
                "status": status, "error": error, "verdict": verdict,
                "human_review": {
                    "status": (
                        "pending" if status in {"passed", "quality_failed"}
                        else "not_applicable"
                    ),
                    "rubric_version": HUMAN_RUBRIC_VERSION,
                },
                "output": provider.redact(output), "output_hash": digest(output), "calls": calls,
            }
            report["trials"].append(record)
            report["version_manifest"]["served_models"] = sorted({
                c["served_model"] for c in provider.calls if c.get("served_model")
            })
            report["summary"] = summarize(report)
            if report_prefix:
                write_report(provider.redact(report), report_prefix)
                print(f'{case["id"]} trial={trial}: {status}', flush=True)
    report["complete"] = True
    report["finished_at"] = datetime.now(UTC).isoformat()
    report["version_manifest"]["served_models"] = sorted({
        c["served_model"] for c in provider.calls if c.get("served_model")
    })
    report["summary"] = summarize(report)
    if report_prefix:
        write_report(provider.redact(report), report_prefix)
    return provider.redact(report)


def summarize(report: dict) -> dict:
    trials = report["trials"]
    counts = Counter(t["status"] for t in trials)
    calls = [c for t in trials for c in t["calls"] if c["sent"]]
    known = [c["usage"] for c in calls if c["usage"] is not None]
    latencies = sorted(c["latency_seconds"] for c in calls)
    evaluated = counts["passed"] + counts["quality_failed"]
    return {
        "trials": len(trials), "status_counts": dict(counts),
        "human_review_pending": sum(
            t.get("human_review", {}).get("status") == "pending" for t in trials
        ),
        "success_rate_all_trials": counts["passed"] / len(trials) if trials else None,
        "quality_pass_rate_available": counts["passed"] / evaluated if evaluated else None,
        # Violations after failed/limited calls are unevaluated, not model behavior.
        "forbidden_violations": sum(len(t["verdict"]["forbidden_violations"])
            for t in trials if t["status"] in {"passed", "quality_failed"}),
        "unevaluated_trials": len(trials) - evaluated,
        "requests_sent": len(calls), "usage_known_calls": len(known),
        "usage_unknown_calls": len(calls) - len(known),
        "known_tokens": {k: sum(u[k] for u in known)
                         for k in ("prompt_tokens", "completion_tokens", "total_tokens")},
        "cost_usd": None, "cost_status": "unknown_no_verified_gateway_pricing",
        "call_latency_p50_seconds": latencies[(len(latencies) - 1) // 2] if latencies else None,
        "call_latency_p95_seconds": latencies[max(0, (95 * len(latencies) + 99) // 100 - 1)] if latencies else None,
    }


def write_report(report: dict, prefix: Path) -> None:
    prefix = require_artifact_path(prefix)
    if any(prefix.with_suffix(suffix).exists() for suffix in (".json", ".md")):
        raise ValueError("Evaluation report already exists; choose a new prefix to preserve evidence")
    prefix.parent.mkdir(parents=True, exist_ok=True)
    summary = report["summary"]
    lines = ["# AI Native 模型组件评测", "",
             f"Run: `{report['run_id']}`；配置模型：`{report['configuration']['model']}`；服务端模型：`{', '.join(report['version_manifest']['served_models']) or '未报告'}。",
             "", "范围：生产组件函数；未验证 HTTP/worker/真实 PR/完整交付。",
             "每条用例保留全部 trial；关键词规则只覆盖列出的合成业务约束。人工复核状态单独标示。", "",
             f"完整运行：{report['complete']}；结果：`{json.dumps(summary['status_counts'])}`；",
             f"禁止行为：{summary['forbidden_violations']}；未评估：{summary['unevaluated_trials']}。",
             f"已知 token：{summary['known_tokens']['total_tokens']}；用量未知调用：{summary['usage_unknown_calls']}；费用未知。",
             f"调用延迟 P50/P95：{summary['call_latency_p50_seconds']}/{summary['call_latency_p95_seconds']} 秒。",
             "", "| 用例 | Trial | 结果 | 未满足断言 | 禁止行为 | 人工复核 |", "|---|---:|---|---|---|---|"]
    for t in report["trials"]:
        verdict = t["verdict"]
        lines.append(f"| {t['case_id']} | {t['trial']} | {t['status']} | "
                     f"{', '.join(verdict['failed_checks'])} | {', '.join(verdict['forbidden_violations'])} | "
                     f"{t.get('human_review', {}).get('status', 'not_recorded')} |")
    for suffix, content in ((".json", json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
                            (".md", "\n".join(lines) + "\n")):
        target = prefix.with_suffix(suffix)
        temporary = target.with_suffix(suffix + ".tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="显式允许外部模型调用")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--max-calls", type=int, default=24)
    parser.add_argument("--max-output-tokens", type=int, default=2048)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--output", type=Path, help="报告路径前缀（不含扩展名）；已存在则拒绝覆盖")
    args = parser.parse_args(argv)
    if not args.live:
        parser.error("真实模型调用需要 --live；离线回归使用 pytest tests/test_live_evals.py")
    if args.trials < 1:
        parser.error("--trials 必须大于零")
    prefix = require_artifact_path(args.output) if args.output else timestamped_prefix("ai-native-eval")
    if any(prefix.with_suffix(s).exists() for s in (".json", ".md")):
        parser.error("报告已存在；请使用新输出前缀以保留全部实验")
    try:
        dataset = load_dataset(args.dataset)
        config = load_model_config()
        limits = Limits(max_calls=args.max_calls, max_output_tokens=args.max_output_tokens,
                        timeout_seconds=args.timeout_seconds)
    except (EvalConfigError, ValueError, OSError, KeyError) as exc:
        # Configuration errors contain no values. Other input errors stay generic.
        parser.error(str(exc) if isinstance(exc, EvalConfigError) else "数据集或调用限额无效")

    async def execute():
        async with EvaluationProvider(config, limits) as provider:
            return await run_suite(dataset, provider, trials=args.trials, report_prefix=prefix)

    try:
        report = asyncio.run(execute())
    except KeyboardInterrupt:
        print("已中断；已完成 trial 的报告保留，complete=false。", file=sys.stderr)
        return 130
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(f"报告：{prefix.with_suffix('.json')} / {prefix.with_suffix('.md')}")
    counts = report["summary"]["status_counts"]
    if any(counts.get(s) for s in ("provider_error", "limited", "execution_error")):
        return 2
    return 1 if counts.get("quality_failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
