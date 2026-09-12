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

from app.ai.agents.change_snapshot import capture_change_snapshot
from app.ai.agents.code_tools import _resolve_project_workspace, _git
from app.ai.agents.findings import (
    FINDINGS_SCHEMA_INSTRUCTIONS,
    Finding,
    parse_findings_json,
)
from app.ai.agents.tools import AIService

logger = logging.getLogger("app.ai.agents.review_diff")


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

    # P01: the review is based on a COMPLETE change snapshot vs the clone's
    # root — committed, staged, unstaged and untracked files alike. Display
    # text may be truncated per file, but the manifest carries full-content
    # digests.
    _rc, root_out, _ = await _git(["rev-list", "--max-parents=0", "HEAD"], cwd=str(workspace))
    base_rev = root_out.strip().splitlines()[0] if _rc == 0 and root_out.strip() else "HEAD"
    snapshot = await capture_change_snapshot(str(workspace), base_rev)

    if not snapshot.files:
        # No changes to review — return empty list, open_pr handles the
        # "nothing to PR" case itself.
        return []

    changed_files = "\n".join(
        f"{entry.change}: {entry.path}" for entry in snapshot.files
    )
    diff_parts: list[str] = []
    for entry in snapshot.files:
        if entry.change == "deleted" or entry.binary or not entry.display_text:
            continue
        diff_parts.append(f"--- {entry.path}\n{entry.display_text}")
    diff = "\n".join(diff_parts)[:20000]

    system_msg = (
        FINDINGS_SCHEMA_INSTRUCTIONS
        + "\n\n你是独立审查者，不是这段代码的作者。你不信任作者的判断，"
        "你只相信 diff 里的证据。"
    )
    user_msg = (
        f"变更标题: {title}\n"
        + (f"变更说明: {body}\n" if body else "")
        + f"变更文件:\n{changed_files}\n\n"
        f"diff:\n```diff\n{diff}\n```\n"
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

    try:
        raw = await provider.chat_completion(messages)
    except Exception as exc:  # noqa: BLE001
        logger.warning("review_diff: LLM call failed: %s", exc)
        return [Finding(
            severity="info", file="", line=0,
            description="review 失败（LLM 调用出错），请人工复核 diff。",
            action="ask-user", source="agent",
        )]

    findings = parse_findings_json(raw)
    logger.info("review_diff: %d findings for %s", len(findings), project_id)
    return findings
