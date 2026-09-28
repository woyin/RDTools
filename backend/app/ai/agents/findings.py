"""Finding model — ported (trimmed) from no-mistakes' Finding type.

Context: ADR-0001 Branch F (port no-mistakes gate mechanism, 2026-07-29).
A Finding is the structured unit an independent review pass emits about a
diff. It drives the human-vs-machine split: `auto-fix` is mechanical (a
future thicken executor), `ask-user` needs human judgment, `no-op` is
informational only. The current gate reads the binary condition "any
non-`no-op` finding -> human approval required".

Independence guarantee (Q1): review_diff feeds the LLM ONLY the diff + file
list, never the business agent's ReAct thought/observation chain, so the
reviewer does not inherit the author's bias. This module only describes the
data shape; the prompt construction lives in review_diff.py.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Literal

from pydantic import BaseModel

logger = logging.getLogger("app.ai.agents.findings")

Severity = Literal["error", "warning", "info"]
Action = Literal["no-op", "auto-fix", "ask-user"]
Source = Literal["agent", "static", "user"]


class Finding(BaseModel):
    """One structured review finding about a diff.

    Trimmed from no-mistakes' 10-field Finding: dropped ID (no per-finding
    TUI action), UserInstructions (description carries it when source=user),
       ReviewScope (serves a multi-step pipeline RDTools does not have),
    Category (only meaningful for a combined doc+lint pass).
    """

    severity: Severity
    file: str
    line: int = 0
    description: str
    action: Action = "ask-user"
    source: Source = "agent"
    # P04: the persisted snapshot this finding refers to (traceability).
    snapshot_ref: str | None = None


FINDINGS_SCHEMA_INSTRUCTIONS = """\
你是对抗式代码审查者，不是代码作者。你只看 diff，不继承任何前序推理。
对 diff 里的每个问题产出一个 finding。每个 finding 是一个 JSON 对象，字段：
  - severity: "error" | "warning" | "info"
      error = 会导致 bug / 安全问题 / 破坏现有功能
      warning = 应该改但不阻塞合入的代码质量问题
      info = 建议性观察
  - file: 文件路径
  - line: 行号（整数，不确定时填 0）
  - description: 中文描述这个问题和建议
  - action: "no-op" | "auto-fix" | "ask-user"
      no-op = 纯信息，不需要任何动作
      auto-fix = 机械性修复（格式、拼写、import 排序等）
      ask-user = 需要人判断（逻辑、架构、意图相关）
只输出一个 JSON 对象：{"findings": [...]}。不要输出任何其他内容。
如果 diff 没有问题，输出 {"findings": []}。"""


def _extract_json(text: str) -> str:
    """Return the inner text of a fenced block, or the text unchanged."""
    if not text.startswith("```"):
        return text
    first_newline = text.find("\n")
    if first_newline != -1:
        text = text[first_newline + 1:]
    if text.rstrip().endswith("```"):
        text = text.rstrip()[:-3]
    return text


def _recover_json(text: str) -> Any | None:
    """Fall back to the first {...} block when the text is not bare JSON."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        logger.warning("review output has no JSON object: %.200s", text)
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        logger.warning("review output not parseable: %.200s", text)
        return None


def _parse_payload(text: str) -> list | None:
    """Parse the review payload; returns the findings list or None.

    Fails open (returns None) when the payload is neither a JSON object with
    a ``findings`` key nor a JSON array.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = _recover_json(text)
        if data is None:
            return None
    if isinstance(data, dict):
        items = data.get("findings")
        return items if isinstance(items, list) else []
    return data if isinstance(data, list) else []


def _finding_from_item(item: dict) -> Finding | None:
    """Build a Finding from one JSON item, skipping malformed entries."""
    try:
        return Finding(
            severity=item.get("severity", "info"),
            file=str(item.get("file", "")),
            line=int(item.get("line", 0) or 0),
            description=str(item.get("description", "")),
            action=item.get("action", "ask-user"),
            source="agent",
        )
    except Exception:  # noqa: BLE001
        logger.warning("skipped malformed finding item: %r", item)
        return None


def parse_findings_json(raw: str) -> list[Finding]:
    """Parse the LLM review output into a list of Finding.

    Robust to surrounding prose, fenced code blocks, trailing commas. On any
    failure returns a single info-severity Finding that fails open to the
    human (matches no-mistakes' "unclassifiable finding fails closed").
    """
    if not raw or not raw.strip():
        return []
    items = _parse_payload(_extract_json(raw.strip()))
    if items is None:
        return [_unparseable_finding()]
    findings = [
        finding
        for item in items
        if isinstance(item, dict)
        for finding in [_finding_from_item(item)]
        if finding is not None
    ]
    return findings


def parse_review_findings_json(raw: str) -> tuple[list[Finding], bool]:
    """Parse the strict independent-review response contract.

    Only an object with an explicit ``findings`` list is a completed review.
    Empty transport output, missing keys, wrong top-level shapes, and malformed
    entries must stay distinguishable from the valid ``{"findings": []}``
    clean result. The legacy parser above remains permissive for older callers.
    """
    if not raw or not raw.strip():
        return [], False

    text = _extract_json(raw.strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = _recover_json(text)
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        return [], False

    findings: list[Finding] = []
    for item in data["findings"]:
        if not isinstance(item, dict) or not isinstance(item.get("description"), str):
            return [], False
        finding = _finding_from_item(item)
        if finding is None or not finding.description.strip():
            return [], False
        findings.append(finding)
    return findings, True


def _unparseable_finding() -> Finding:
    return Finding(
        severity="info",
        file="",
        line=0,
        description="review 输出无法解析为 JSON，原始输出已记录。请人工复核 diff。",
        action="ask-user",
        source="agent",
    )
