"""Independent, coverage-aware review of the exact sandbox change snapshot.

The business agent never supplies review evidence. This module captures the
workspace itself, limits the model input explicitly, runs deterministic scans
over added lines, and reports review completeness separately from risk.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from app.ai.agents.change_snapshot import ChangeSnapshot, SnapshotFile, capture_change_snapshot
from app.ai.agents.code_tools import _resolve_project_workspace
from app.ai.agents.adversarial_reviewer import static_adversarial_scan
from app.ai.agents.findings import (
    FINDINGS_SCHEMA_INSTRUCTIONS,
    Finding,
    parse_review_findings_json,
)
from app.ai.agents.tools import AIService

logger = logging.getLogger("app.ai.agents.review_diff")

PROMPT_VERSION = "review_diff.v2"
SEGMENT_BUDGET = 15_000
ReviewStatus = Literal["completed", "partial", "incomplete"]
CoverageStatus = Literal["complete", "partial"]


class ReviewOutcome(list[Finding]):
    """Findings plus the explicit status and exact file coverage of a review.

    It remains list-compatible for existing internal consumers while new gate
    code reads the mandatory status fields and fails closed on incomplete data.
    """

    def __init__(
        self,
        findings: list[Finding],
        *,
        review_status: ReviewStatus,
        coverage_status: CoverageStatus,
        snapshot_id: str,
        covered_files: list[str],
        omitted_files: list[dict[str, str]],
    ) -> None:
        super().__init__(findings)
        self.review_status = review_status
        self.coverage_status = coverage_status
        self.snapshot_id = snapshot_id
        self.covered_files = covered_files
        self.omitted_files = omitted_files
        self.blocking = any(finding.severity == "error" for finding in findings)

    @property
    def findings(self) -> list[Finding]:
        return list(self)

    @property
    def auto_approvable(self) -> bool:
        """Advisory only; ``open_pr`` still always pauses for a person."""
        return (
            self.review_status == "completed"
            and self.coverage_status == "complete"
            and not self.blocking
            and all(finding.action == "no-op" for finding in self)
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "review_status": self.review_status,
            "coverage_status": self.coverage_status,
            "snapshot_id": self.snapshot_id,
            "covered_files": self.covered_files,
            "omitted_files": self.omitted_files,
            "findings": [finding.model_dump() for finding in self],
            "blocking": self.blocking,
            "auto_approvable": self.auto_approvable,
        }


@dataclass(frozen=True, slots=True)
class _ReviewUnit:
    entry: SnapshotFile
    text: str


def _snapshot_id(snapshot: ChangeSnapshot) -> str:
    encoded = json.dumps(
        snapshot.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return f"snapshot:v1:{hashlib.sha256(encoded.encode()).hexdigest()}"


def _make_segments(snapshot: ChangeSnapshot) -> tuple[list[list[_ReviewUnit]], dict[str, int]]:
    units: list[_ReviewUnit] = []
    totals: dict[str, int] = {}
    for entry in snapshot.files:
        if entry.change == "deleted" or entry.binary or entry.display_text is None:
            continue
        header_size = len(f"--- {entry.path}\n") + 2
        chunk_size = max(1, SEGMENT_BUDGET - header_size)
        text = entry.display_text
        chunks = [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)] or [""]
        totals[entry.path] = len(chunks)
        units.extend(_ReviewUnit(entry, chunk) for chunk in chunks)

    segments: list[list[_ReviewUnit]] = []
    current: list[_ReviewUnit] = []
    used = 0
    for unit in units:
        cost = len(f"--- {unit.entry.path}\n") + len(unit.text) + 2
        if current and used + cost > SEGMENT_BUDGET:
            segments.append(current)
            current, used = [], 0
        current.append(unit)
        used += cost
    if current:
        segments.append(current)
    return segments, totals


async def _snapshot_added_diff(workspace: str, snapshot: ChangeSnapshot) -> str:
    """Return tracked added lines plus untracked file contents for static scans."""
    base = snapshot.base_revision or "HEAD"
    process = await asyncio.create_subprocess_exec(
        "git", "diff", "--no-ext-diff", "--unified=0", base, "--",
        cwd=workspace,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode != 0:
        raise RuntimeError(f"git diff failed: {stderr.decode(errors='replace')[:200]}")

    diff = stdout.decode(errors="replace")
    supplemental: list[str] = []
    for entry in snapshot.files:
        if entry.change != "added" or entry.display_text is None:
            continue
        # git diff does not include untracked files. Duplicates for committed
        # additions are harmless because static_adversarial_scan de-duplicates.
        added_lines = "\n".join(f"+{line}" for line in entry.display_text.splitlines())
        supplemental.append(f"diff --git a/{entry.path} b/{entry.path}\n+++ b/{entry.path}\n{added_lines}")
    return "\n".join((diff, *supplemental))


def _omission_map(snapshot: ChangeSnapshot) -> dict[str, str]:
    omitted: dict[str, str] = {}
    for item in snapshot.omitted:
        path = str(item.get("path") or "*")
        omitted[path] = str(item.get("reason") or "snapshot_omitted")
    return omitted


async def run_independent_review(
    svc: AIService,
    *,
    project_id: str,
    title: str,
    body: str = "",
) -> ReviewOutcome:
    """Review one bounded segment and report exactly what was not reviewed.

    A valid empty findings array means clean only when the provider returned
    the required schema and all reviewable snapshot files were submitted.
    Other output or provider failures yield ``incomplete``.
    """
    workspace = await _resolve_project_workspace(svc, project_id)
    snapshot = await capture_change_snapshot(str(workspace))
    snapshot_id = _snapshot_id(snapshot)
    segments, segment_file_counts = _make_segments(snapshot)
    first_segment = segments[0] if segments else []
    first_counts: dict[str, int] = {}
    for unit in first_segment:
        first_counts[unit.entry.path] = first_counts.get(unit.entry.path, 0) + 1

    omitted = _omission_map(snapshot)
    covered: list[str] = []
    for entry in snapshot.files:
        if entry.change == "deleted":
            omitted.setdefault(entry.path, "deleted_content_not_captured")
        elif entry.binary:
            omitted.setdefault(entry.path, "binary_file_not_reviewed")
        elif entry.display_text is None:
            omitted.setdefault(entry.path, "content_unavailable")
        elif entry.truncated:
            omitted.setdefault(entry.path, "file_content_truncated")
        elif (
            segment_file_counts.get(entry.path, 0) > 0
            and first_counts.get(entry.path, 0) == segment_file_counts[entry.path]
        ):
            covered.append(entry.path)
        else:
            omitted.setdefault(entry.path, "review_segment_not_submitted")

    segment_text = "\n\n".join(
        f"--- {unit.entry.path}\n{unit.text}" for unit in first_segment
    )
    changed_files = "\n".join(
        f"{entry.change}: {entry.path}" for entry in snapshot.files
    )
    system_msg = (
        FINDINGS_SCHEMA_INSTRUCTIONS
        + "\n\n你是独立审查者，不是这段代码的作者。你不信任作者的判断，"
        "你只相信 diff 里的证据。"
    )
    user_msg = (
        f"变更标题: {title}\n"
        + (f"变更说明: {body}\n" if body else "")
        + f"变更文件清单（不代表均已审查）:\n{changed_files}\n\n"
        + (f"本次实际提交审查的文件内容:\n```\n{segment_text}\n```\n" if segment_text else "")
        + ("注意：部分快照内容未提交审查；本次不能报告全覆盖。\n" if omitted else "")
    )
    messages = [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg},
    ]

    findings: list[Finding] = []
    provider = getattr(svc, "provider", None)
    llm_complete = False
    if not first_segment:
        # An unchanged snapshot is vacuously reviewed. If there are deleted,
        # binary, or omitted files, the review remains partial below.
        llm_complete = True
    elif provider is None:
        findings.append(_incomplete_finding("AI provider 未配置"))
    else:
        try:
            raw = await provider.chat_completion(messages)
        except Exception as exc:  # noqa: BLE001
            logger.warning("review_diff: LLM call failed: %s", type(exc).__name__)
            raw = ""
        findings, llm_complete = parse_review_findings_json(raw)
        if not llm_complete:
            findings.append(_incomplete_finding("模型输出为空或不符合 findings 结构"))

    static_scan_failed = False
    try:
        added_diff = await _snapshot_added_diff(str(workspace), snapshot)
        findings.extend(static_adversarial_scan(added_diff))
    except Exception as exc:  # noqa: BLE001
        logger.warning("review_diff: static scan failed: %s", type(exc).__name__)
        omitted.setdefault("*", "static_scan_failed")
        static_scan_failed = True

    coverage_status: CoverageStatus = "partial" if omitted else "complete"
    if not llm_complete or static_scan_failed:
        review_status: ReviewStatus = "incomplete"
    elif omitted:
        review_status = "partial"
    else:
        review_status = "completed"

    for finding in findings:
        finding.snapshot_ref = snapshot_id

    db = getattr(svc, "db", None)
    if db is not None:
        from app.models.agent_run import ReviewRecord

        db.add(ReviewRecord(
            project_id=uuid.UUID(project_id),
            snapshot_ref=snapshot_id,
            prompt_version=PROMPT_VERSION,
            model_name=getattr(provider, "model", None),
            review_status=review_status,
            covered_files=sorted(covered),
            omitted_files=[
                {"path": path, "reason": reason}
                for path, reason in sorted(omitted.items())
            ],
            findings=[finding.model_dump() for finding in findings],
        ))
        await db.flush()

    outcome = ReviewOutcome(
        findings,
        review_status=review_status,
        coverage_status=coverage_status,
        snapshot_id=snapshot_id,
        covered_files=sorted(covered),
        omitted_files=[
            {"path": path, "reason": reason}
            for path, reason in sorted(omitted.items())
        ],
    )
    logger.info(
        "review_diff: status=%s coverage=%s findings=%d project=%s",
        review_status, coverage_status, len(outcome), project_id,
    )
    return outcome


def _incomplete_finding(reason: str) -> Finding:
    return Finding(
        severity="info",
        file="",
        line=0,
        description=f"review 不完整：{reason}；需人工复核完整变更。",
        action="ask-user",
        source="agent",
    )
