"""One-command replay of cached model outputs for the feature eval suite.

Rule of thumb (docs/ai-quality-evaluation.md, 重放规则): when only validation
or post-processing changed (graders, contract checks, semantic review
aggregation, parsing, the generation adapter), verify against the saved model
outputs of an earlier live run instead of calling the model again. Only
prompt, model, or inference-parameter changes justify real calls.

Modes:
  default         --replay-from: current product parser + grader over the
                   saved outputs (validator changes).
  --generation    --replay-from --replay-generation: saved raw completions
                   through the current generation adapter (post-processing
                   changes). Zero new calls either way.

Usage (from backend/):
  uv run python scripts/replay-evals.py ../eval-artifacts/原报告.json [--generation]
  uv run python scripts/replay-evals.py --latest [--generation]

The replayed report records evidence_kind and replay_source_hash pointing at
the source report. Dataset selection flags (--dataset, --include-heldout,
--case-ids) are forwarded. The dataset hash and model must match the source
report; the runner enforces this via regrade metadata.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
os.environ["RDTOOLS_DOTENV_DISABLED"] = "1"

from evals.features.runner import main as runner_main  # noqa: E402


def _latest_live_report() -> Path:
    artifacts = BACKEND_ROOT.parent / "eval-artifacts"
    for path in sorted(artifacts.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            report = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if report.get("mode") == "live" and report.get("cases"):
            return path
    raise SystemExit(f"no live eval report with saved cases found under {artifacts}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("report", nargs="?", type=Path, help="earlier live report json (evidence to replay)")
    parser.add_argument("--latest", action="store_true", help="use the newest live report in eval-artifacts/")
    parser.add_argument("--generation", action="store_true", help="replay through the current generation adapter, not just parser+grader")
    parser.add_argument("--dataset", type=Path, default=None)
    parser.add_argument("--include-heldout", action="store_true")
    parser.add_argument("--case-ids", default=None)
    parser.add_argument("--output", type=Path, default=None, help="report prefix under eval-artifacts/ (default: replay-<source>-<ts>)")
    args = parser.parse_args(argv)

    if bool(args.report) == args.latest:
        parser.error("give exactly one of <report.json> or --latest")
    source = args.report if args.report else _latest_live_report()
    source = source.resolve()
    if not source.exists():
        raise SystemExit(f"report not found: {source}")

    # Match the source report's dataset automatically: reports frozen on the
    # full core suite (development + holdout) need --include-heldout, or the
    # runner rejects the replay with "Replay requires the identical dataset".
    auto_heldout = False
    if not args.dataset and not args.include_heldout:
        try:
            auto_heldout = json.loads(source.read_text()).get("cohort") == "development_and_heldout"
        except (OSError, ValueError):
            pass

    runner_args = [
        "--replay-from", str(source),
        *(["--replay-generation"] if args.generation else []),
        *(["--dataset", str(args.dataset)] if args.dataset else []),
        *(["--include-heldout"] if args.include_heldout or auto_heldout else []),
        *(["--case-ids", args.case_ids] if args.case_ids else []),
        "--output", str(args.output or (
            BACKEND_ROOT.parent / "eval-artifacts" / f"replay-{source.stem}-{time.strftime('%Y%m%dT%H%M%S')}"
        )),
    ]
    print(f"replay source: {source}")
    print(f"uv run python -m evals.features.runner {' '.join(runner_args)}")
    return runner_main(runner_args)


if __name__ == "__main__":
    sys.exit(main())
