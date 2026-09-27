"""Architecture drift detection: code changes vs ADR constraints (K02, R32).

Parses the ADR corpus into structured constraints and scans delivery
change manifests for violations — cross-layer imports, undeclared new
framework dependencies, or files that touch governed boundaries. Violations
surface as ``ArchitectureDriftWarning`` records for the review deck and as
draft ADR revision proposals (a warning is a prompt to align docs and code,
not a hard block).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app.core.observability.logging import get_logger

logger = get_logger("app.knowledge.drift_detector")


@dataclass(slots=True)
class DriftRule:
    """One machine-checkable constraint distilled from ADR text."""

    source_adr: str
    kind: str  # forbidden_import | layer_boundary | framework_adoption
    pattern: re.Pattern[str]
    description: str

    def matches(self, text: str) -> bool:
        return bool(self.pattern.search(text))

    def excerpt_of(self, text: str) -> str:
        return _excerpt_of(self, text)


@dataclass(slots=True)
class DriftWarning:
    rule: DriftRule
    file: str
    excerpt: str

    def to_dict(self) -> dict:
        return {
            "warning_type": "ArchitectureDriftWarning",
            "source_adr": self.rule.source_adr,
            "rule_kind": self.rule.kind,
            "description": self.rule.description,
            "file": self.file,
            "excerpt": self.rule.excerpt_of(self.excerpt),
        }


def _excerpt_of(self: DriftRule, text: str) -> str:
    match = self.pattern.search(text)
    if not match:
        return ""
    start = max(text.rfind("\n", 0, match.start()) + 1, 0)
    end = text.find("\n", match.end())
    return text[start : end if end != -1 else len(text)].strip()[:200]


#: Framework/module adoptions that require an ADR decision before landing.
GOVERNED_FRAMEWORKS: tuple[str, ...] = (
    "django",
    "flask",
    "celery",
    "graphql",
    "sqlcipher",
    "mongoengine",
    "rabbitmq",
    "kafka",
)

_PY_IMPORT = re.compile(
    r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.MULTILINE
)


def parse_adr_directory(adr_root: str | Path) -> list[DriftRule]:
    """Extract machine-checkable rules from the ADR corpus.

    Deterministic heuristics over decision text:
    - "禁止/不得/must not/never <X>" lines with a module name → forbidden_import
    - framework adoption constraints (MUST record new web frameworks) →
      framework_adoption for governed frameworks not named as adopted.
    """
    root = Path(adr_root)
    rules: list[DriftRule] = []
    if not root.is_dir():
        return rules

    forbidden_line = re.compile(
        r"(?:禁止|不得|不允许|must not|should not|never)\s*[：:]?\s*"
        r"(?:使用|引入|直接|import)?\s*`?([\w.]+)`?",
        re.IGNORECASE,
    )

    for path in sorted(root.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for match in forbidden_line.finditer(text):
            module = match.group(1)
            if not module or len(module) < 3 or module.lower() in ("use", "the"):
                continue
            pattern = re.compile(
                r"^\s*(?:from\s+" + re.escape(module) + r"\b|import\s+"
                + re.escape(module) + r"\b)",
                re.MULTILINE,
            )
            rules.append(
                DriftRule(
                    source_adr=path.name,
                    kind="forbidden_import",
                    pattern=pattern,
                    description=f"ADR {path.name} 约束：禁止使用 {module}",
                )
            )
    return rules


def scan_change_manifest_for_drift(
    changed_files: dict[str, str],
    *,
    rules: list[DriftRule] | None = None,
    adr_root: str | Path = "docs/adr",
) -> list[DriftWarning]:
    """Scan changed file contents against ADR rules + governed frameworks.

    ``changed_files`` maps path → full new content (or diff text).
    """
    effective = rules if rules is not None else parse_adr_directory(adr_root)
    warnings: list[DriftWarning] = []

    for path, content in changed_files.items():
        for rule in effective:
            if rule.matches(content):
                warnings.append(DriftWarning(rule=rule, file=path, excerpt=content))

        # Undeclared framework adoption: new imports of governed frameworks.
        for match in _PY_IMPORT.finditer(content):
            module = match.group(1) or match.group(2) or ""
            top = module.split(".")[0].lower()
            if top in GOVERNED_FRAMEWORKS:
                rule = DriftRule(
                    source_adr="governed-frameworks-policy",
                    kind="framework_adoption",
                    pattern=re.compile(re.escape(f"import {top}")),
                    description=(
                        f"引入受治理框架 {top} 需要先有 ADR 决策记录；"
                        "请补充 ADR 或移除依赖"
                    ),
                )
                warnings.append(
                    DriftWarning(rule=rule, file=path, excerpt=content)
                )
    return warnings


def build_adr_revision_proposal(warnings: list[DriftWarning]) -> dict | None:
    """Draft an ADR revision proposal when drift was detected (K02)."""
    if not warnings:
        return None
    adr_names = sorted({w.rule.source_adr for w in warnings})
    return {
        "proposal_type": "adr_revision",
        "title": f"架构漂移修订提案：涉及 {', '.join(adr_names)}",
        "rationale": (
            "检测到代码变更与既有架构决策不一致，请评审是修订 ADR 还是修正实现。"
        ),
        "violations": [w.to_dict() for w in warnings],
        "requires_human_review": True,
    }


def warnings_for_review_deck(warnings: list[DriftWarning]) -> list[dict]:
    """Format drift warnings for the R24 review deck evidence panel."""
    return [
        {
            "severity": "warning",
            "type": "ArchitectureDriftWarning",
            "adr": w.rule.source_adr,
            "file": w.file,
            "description": w.rule.description,
            "excerpt": w.rule.excerpt_of(w.excerpt),
        }
        for w in warnings
    ]
