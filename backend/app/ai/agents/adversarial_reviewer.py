"""Adversarial Reviewer Agent (A11, R27).

A dedicated "fault-finding" pass that runs BEFORE human gating:

1. Deterministic static scans for the highest-signal defects:
   hardcoded credentials, SQL string concatenation, unsafe global mutation
   in async code (race conditions), bare except swallowing failures.
2. An independent adversarial LLM pass (does not inherit the coder's
   reasoning) over the same diff.
3. A quality gate: any ``error``-severity finding blocks the delivery from
   reaching the human review deck — the coder must fix and resubmit first.

Findings attach to the delivery evidence as structured records.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ai.agents.findings import Finding, parse_findings_json
from app.core.observability.logging import get_logger

logger = get_logger("app.ai.agents.adversarial_reviewer")

BLOCKING_SEVERITY = "error"

#: (pattern, description, category) static adversarial scans.
SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*[\"'][^\"']{8,}[\"']"),
        "疑似硬编码凭据（API key / secret / password / token 字面量）",
    ),
    (
        re.compile(r"(?i)AKIA[0-9A-Z]{16}"),
        "疑似硬编码 AWS Access Key",
    ),
    (
        re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"),
        "疑似硬编码私钥",
    ),
)

SQL_INJECTION_PATTERN = re.compile(
    r"(?i)(?:execute|executemany|text)\s*\(\s*f?[\"']"
    r"(?:SELECT|INSERT|UPDATE|DELETE)[^'\"\n]*['\"]?\s*[+%]?\s*f?['\"]?[\w\s]*[{\'\"]",
)
RACE_PATTERN = re.compile(
    r"(?i)async\s+def\s+\w+[^:]*:\s*\n(?:.|\n)*?\bglobal\s+\w+"
)
BARE_EXCEPT_PATTERN = re.compile(r"except\s*:\s*(?:\n|\s*pass)")

STATIC_SCANS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (SQL_INJECTION_PATTERN, "疑似 SQL 拼接，存在注入风险；请改用参数化查询", "security"),
    (RACE_PATTERN, "async 函数内使用 global 共享状态，存在并发竞态；请改用局部状态或锁", "concurrency"),
    (
        BARE_EXCEPT_PATTERN,
        "裸 except 会吞掉所有异常（含取消），请捕获具体异常类型",
        "error-handling",
    ),
)


@dataclass(slots=True)
class AdversarialReport:
    """Combined static + LLM review verdict for one delivery."""

    findings: list[Finding] = field(default_factory=list)
    blocking: bool = False
    mode: str = "static"

    @property
    def blocking_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == BLOCKING_SEVERITY]

    def to_dict(self) -> dict:
        return {
            "blocking": self.blocking,
            "mode": self.mode,
            "findings": [
                {
                    "severity": f.severity,
                    "file": f.file,
                    "line": f.line,
                    "description": f.description,
                    "action": f.action,
                }
                for f in self.findings
            ],
        }


def _scan_added_line(content: str, diff_text: str, current_file: str) -> list[Finding]:
    """Scan one added line with the secret and static-defect patterns."""
    findings: list[Finding] = []
    for pattern, description in SECRET_PATTERNS:
        if pattern.search(content):
            findings.append(
                Finding(
                    severity="error",
                    file=current_file,
                    line=0,
                    description=f"[static/security] {description}",
                    action="ask-user",
                    source="static",
                )
            )
    for pattern, description, category in STATIC_SCANS:
        if category == "concurrency" and not pattern.search(diff_text):
            continue
        if category != "concurrency" and pattern.search(content):
            findings.append(
                Finding(
                    severity="error" if category in ("security", "concurrency") else "warning",
                    file=current_file,
                    line=0,
                    description=f"[static/{category}] {description}",
                    action="ask-user",
                    source="static",
                )
            )
    return findings


def _dedupe_findings(findings: list[Finding]) -> list[Finding]:
    """Drop identical findings repeated on the same file."""
    seen: set[tuple[str, str, str]] = set()
    unique: list[Finding] = []
    for f in findings:
        key = (f.file, f.severity, f.description)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def static_adversarial_scan(diff_text: str) -> list[Finding]:
    """Deterministic high-signal scans over the diff text.

    Only ADDED lines (starting with '+') are scanned so pre-existing issues
    outside this change are not attributed to the delivery.
    """
    findings: list[Finding] = []
    current_file = ""
    for line in (diff_text or "").splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
            continue
        if line.startswith("+++"):
            current_file = line[4:].lstrip("b/")
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        findings.extend(_scan_added_line(line[1:], diff_text, current_file))
    return _dedupe_findings(findings)


async def run_adversarial_review(
    diff_text: str,
    *,
    provider=None,
) -> AdversarialReport:
    """Full adversarial pass: static scans + optional independent LLM review."""
    findings = static_adversarial_scan(diff_text)
    mode = "static"

    if provider is not None:
        mode = "static+llm"
        try:
            from app.ai.agents.findings import FINDINGS_SCHEMA_INSTRUCTIONS

            raw = await provider.chat_completion(
                [
                    {"role": "system", "content": FINDINGS_SCHEMA_INSTRUCTIONS},
                    {
                        "role": "user",
                        "content": f"审查以下 diff（对抗模式，专挑缺陷）：\n\n{diff_text}",
                    },
                ]
            )
            findings.extend(parse_findings_json(raw))
        except Exception as exc:  # noqa: BLE001 — degrade, never block on LLM failure
            logger.warning("adversarial LLM pass failed, static-only verdict: %s", exc)
            mode = "static"

    blocking = any(f.severity == BLOCKING_SEVERITY for f in findings)
    return AdversarialReport(findings=findings, blocking=blocking, mode=mode)
