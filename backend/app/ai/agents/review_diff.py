"""``review_diff`` — independent adversarial review of the sandbox diff.

Context: ADR-0001 Branch F (port no-mistakes gate mechanism, 2026-07-29),
decision Q1 (gamma): an independent review pass that does NOT inherit the
business agent's ReAct dialogue. This tool feeds the LLM ONLY the diff +
file list + title, never the business agent's thought/observation chain,
so the reviewer does not adopt the author\'s bias.

This is NOT an approval-gated tool and NOT registered in AGENT_TOOLS — it
is invoked internally by the runtime as part of the `open_pr` gate (Q3a
decision p2: runtime-level hard injection). The business agent never
schedules review itself.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from app.ai.agents.change_snapshot import capture_change_snapshot
from app.ai.agents.code_tools import _resolve_project_workspace
from app.ai.agents.findings import (
    FINDINGS_SCHEMA_INSTRUCTIONS,
    Finding,
    parse_findings_json,
)
from app.ai.agents.tools import AIService

logger = logging.getLogger("app.ai.agents.review_diff")

PROMPT_VERSION = "review_diff.v1"


async def run_independent_review(
    svc: AIService,
    *,
    project_id: str,
    title: str,
    body: str = "",
) -> list[Finding]:
    """Run a single independent LLM review pass over the sandbox diff.

    Returns a list of Finding (possibly empty). On any LLM/parse failure
    returns a single info-severity Finding that fails open to the human.

    Independence (Q1): builds the messages from scratch with ONLY diff
    context. Never reads svc.conversation history or any prior step.
    """
    workspace = await _resolve_project_workspace(svc, project_id)

    # P01/P04: the review consumes a COMPLETE persisted snapshot — committed,
    # staged, unstaged and untracked files alike. New files are never skipped
    # for being unstaged. Display text may be truncated per file; the
    # manifest carries full-content digests and drives Findings traceability.
    snapshot = await capture_change_snapshot(str(workspace))
    snapshot_ref = f"snapshot:{snapshot.base_revision}:{snapshot.head_revision or 'no-head'}:{uuid.uuid4().hex[:8]}"

    if not snapshot.files:
        return []

    # Segment by explicit budget: 15000 chars per segment, later segments
    # noted as partial coverage.
    BUDGET = 15000
    segments: list[list[Any]] = []
    current: list[Any] = []
    used = 0
    for entry in snapshot.files:
        size = len(entry.display_text or "")
        if current and used + size > BUDGET:
            segments.append(current)
            current, used = [], 0
        current.append(entry)
        used += size
    if current:
        segments.append(current)

    changed_files = "\n".join(
        f"{entry.change}: {entry.path}" for entry in snapshot.files
    )
    covered = [e.path for e in snapshot.files]
    partial = len(segments) > 1
    segment_text = "\n\n".join(
        f"--- {e.path}\n{e.display_text or ''}"
        for e in segments[0]
        if e.change != "deleted" and not e.binary and e.display_text
    )

    system_msg = (
        FINDINGS_SCHEMA_INSTRUCTIONS
        + "\n\n你是独立审查者，不是这段代码的作者。你不信任作者的判断，"
        "你只相信 diff 里的证据。"
    )
    user_msg = (
        f"变更标题: {title}\n"
        + (f"变更说明: {body}\n" if body else "")
        + f"变更文件:\n{changed_files}\n\n"
        + (f"变更内容（分段，可能不完整）:\n```\n{segment_text}\n```\n" if segment_text else "")
        + ("注意：变更过大，本次仅覆盖部分文件（partial）。\n" if partial else "")
    )
    messages = [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg},
    ]

    provider = getattr(svc, "provider", None)
    if provider is None:
        logger.warning("review_diff: no provider on service; skipping")
        return [Finding(
            severity="info", file="", line=0,
            description="review 跳过：AI provider 未配置。请人工复核 diff。",
            action="ask-user", source="agent",
        )]

    # Parse failures are structured: they mean "review incomplete", never
    # "zero problems".
    parse_failed = False
    try:
        raw = await provider.chat_completion(messages)
    except Exception as exc:  # noqa: BLE001
        logger.warning("review_diff: LLM call failed: %s", exc)
        raw = ""
        parse_failed = True

    findings = [] if parse_failed else parse_findings_json(raw)
    if not parse_failed and not findings:
        # A parseable reply with zero findings is a genuine clean review.
        pass

    # Persist the review record bound to the snapshot (P04).
    db = getattr(svc, "db", None)
    if db is not None:
        from app.models.agent_run import ReviewRecord

        db.add(ReviewRecord(
            project_id=uuid.UUID(project_id),
            snapshot_ref=snapshot_ref,
            prompt_version=PROMPT_VERSION,
            model_name=getattr(provider, "model", None),
            review_status=(
                "failed" if parse_failed
                else ("partial" if partial else "completed")
            ),
            covered_files=covered,
            omitted_files=[
                {"path": o.get("path"), "reason": o.get("reason")}
                for o in snapshot.omitted
            ],
            findings=[f.model_dump() for f in findings],
        ))
        await db.flush()

    if parse_failed:
        return [Finding(
            severity="info", file="", line=0,
            description="review 失败（LLM 调用/解析出错），请人工复核 diff。",
            action="ask-user", source="agent",
        )]

    if partial:
        for f in findings:
            f.snapshot_ref = snapshot_ref
    logger.info("review_diff: %d findings for %s (partial=%s)", len(findings), project_id, partial)
    return findings
