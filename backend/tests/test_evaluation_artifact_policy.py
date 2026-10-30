"""Keep raw evaluation reports out of Git-tracked product/docs trees."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from evals.artifacts import EVAL_ARTIFACTS_DIR, require_artifact_path


def test_evaluation_outputs_are_confined_to_ignored_artifact_store(tmp_path):
    accepted = require_artifact_path(EVAL_ARTIFACTS_DIR / "new-report.json")
    assert accepted == EVAL_ARTIFACTS_DIR / "new-report.json"
    try:
        require_artifact_path(tmp_path / "docs" / "verification" / "raw.json")
    except ValueError as exc:
        assert str(exc) == "Evaluation outputs must be written under eval-artifacts/"
    else:
        raise AssertionError("tracked docs output path was accepted")


def test_git_tracks_no_raw_evaluation_outputs_or_oversized_evidence():
    root = Path(__file__).resolve().parents[2]
    output = subprocess.check_output(
        ["git", "ls-files", "-z", "docs", "backend/evals"], cwd=root,
    )
    paths = [item for item in output.decode().split("\0") if item]
    assert "docs/verification/raw-evidence-manifest.json" in paths
    manifest = json.loads((root / "docs/verification/raw-evidence-manifest.json").read_text())
    tracked_set = set(paths)
    raw_report_paths = {entry["original_path"] for entry in manifest["entries"]}
    assert raw_report_paths.isdisjoint(tracked_set)
    forbidden: list[str] = []
    oversized: list[str] = []
    for relative in paths:
        path = root / relative
        if not path.is_file():
            continue  # staged deletion is already absent from the index listing
        lower = relative.lower()
        suffix = path.suffix.lower()
        in_docs = relative.startswith("docs/")
        in_verification = relative.startswith("docs/verification/")
        in_eval_results = relative.startswith("backend/evals/results/")
        is_manifest = relative == "docs/verification/raw-evidence-manifest.json"
        if ((in_verification and suffix in {".json", ".patch", ".log"} and not is_manifest)
                or suffix in {".patch", ".log"} and (in_docs or relative.startswith("backend/evals/"))
                or in_eval_results
                or ("raw-response" in lower or "raw_response" in lower or "replay" in lower
                    or "smoke" in lower or "live-eval" in lower or "evaluation-output" in lower)
                and suffix in {".json", ".patch", ".log"}):
            forbidden.append(relative)
        # This pre-existing machine task inventory is user-owned and cannot be
        # changed in this task; keep the exception to this one exact path.
        # The plan's execution log is likewise append-only by acceptance
        # protocol (rounds only append; history is never rewritten), and the
        # round protocol requires per-issue commit/test mappings and gate
        # records to be written into it, so it grows monotonically like
        # tasks.json. Keep the exception to this one exact path.
        # The illustrated user manual ships full-resolution screenshots and
        # one long page; it is product documentation, not evaluation evidence,
        # so the size guard does not apply to it.
        allowed_oversized = relative in {
            "docs/plans/2026-09-28-jira-replacement/tasks.json",
            "docs/plans/2026-09-28-jira-replacement/execution-log.md",
        } or relative.startswith("docs/manual/")
        if path.stat().st_size > 200_000 and not allowed_oversized:
            oversized.append(f"{relative} ({path.stat().st_size} bytes)")
    assert forbidden == [], f"tracked raw evaluation output(s): {forbidden}"
    assert oversized == [], f"tracked file(s) exceed 200 KB: {oversized}"
