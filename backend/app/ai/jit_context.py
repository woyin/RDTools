"""Just-in-time minimal context bundle compiler (C10, R31).

Instead of dumping whole-project context into a prompt, the JIT compiler
assembles the smallest sufficient slice for one task:

- interface summaries of the files named in the task (stack traces, target
  files), extracting Python signatures/definitions rather than full bodies;
- the learned constraints for the project (K01) as hard rules;
- the task's executable DoD summary.

The compiled bundle is bounded by an approximate token budget so attention
stays on-task and cost stays predictable. Anything that does not fit is
recorded as ``omitted`` — never silently truncated mid-symbol.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger
from app.knowledge.learned_constraints import get_context_constraints

logger = get_logger("app.ai.jit_context")

#: Rough token budget for the compiled bundle (1 token ≈ 4 chars).
DEFAULT_TOKEN_BUDGET = 8000
_CHARS_PER_TOKEN = 4

_DEF_PATTERN = re.compile(
    r"^(?:async\s+def|def|class)\s+\w+|^[A-Z_][A-Z0-9_]*\s*[:=]|^@\w+",
)


@dataclass(slots=True)
class ContextEntry:
    kind: str
    ref: str
    text: str
    truncated: bool = False
    omitted_chars: int = 0

    @property
    def approx_tokens(self) -> int:
        return len(self.text) // _CHARS_PER_TOKEN


@dataclass(slots=True)
class JITBundle:
    work_item_id: uuid.UUID | None
    entries: list[ContextEntry] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    token_budget: int = DEFAULT_TOKEN_BUDGET

    @property
    def approx_tokens(self) -> int:
        return sum(e.approx_tokens for e in self.entries)

    def to_dict(self) -> dict[str, Any]:
        return {
            "work_item_id": str(self.work_item_id) if self.work_item_id else None,
            "token_budget": self.token_budget,
            "approx_tokens": self.approx_tokens,
            "entries": [
                {
                    "kind": e.kind,
                    "ref": e.ref,
                    "sha256": hashlib.sha256(e.text.encode()).hexdigest()[:16],
                    "text": e.text,
                    "truncated": e.truncated,
                    "omitted_chars": e.omitted_chars,
                }
                for e in self.entries
            ],
            "omitted": self.omitted,
        }


def extract_python_interface(source: str, *, max_lines: int = 400) -> str:
    """Interface slice: signatures/definitions/decorators, not full bodies.

    Keeps the top-of-file imports (context for types) plus every
    def/class/assignment header line. Bodies are elided with a marker.
    """
    if not source:
        return ""
    lines = source.splitlines()
    kept: list[str] = []
    imports_done = False
    for line in lines[: max_lines * 2]:
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")) and not imports_done:
            kept.append(line)
            continue
        imports_done = True
        if _DEF_PATTERN.match(line):
            kept.append(line)
        elif stripped.startswith('"""') or stripped.startswith("'''"):
            kept.append(line)  # keep docstring openers for readability
    text = "\n".join(kept)
    if len(kept) > max_lines:
        text = "\n".join(kept[:max_lines]) + "\n# ... (interface truncated)"
    return text


def _fit_entry(entry: ContextEntry, remaining_tokens: int) -> ContextEntry | None:
    """Clip an entry into the remaining token budget, or drop it entirely."""
    limit_chars = max(remaining_tokens * _CHARS_PER_TOKEN, 0)
    if len(entry.text) <= limit_chars:
        return entry
    suffix = "\n# ... (truncated to fit context budget)"
    if limit_chars - len(suffix) < 200:
        return None  # not worth a sliver
    clipped = entry.text[: limit_chars - len(suffix)]
    # Never cut mid-symbol: back off to the last complete line.
    last_newline = clipped.rfind("\n")
    if last_newline > 0:
        clipped = clipped[:last_newline]
    final = clipped + suffix
    if len(final) > limit_chars:  # guard: suffix + clip must fit
        final = clipped
    return ContextEntry(
        kind=entry.kind,
        ref=entry.ref,
        text=final,
        truncated=True,
        omitted_chars=len(entry.text) - len(clipped),
    )


class _BundleAccumulator:
    """Appends context entries until the compiled bundle's budget is spent."""

    def __init__(self, bundle: JITBundle) -> None:
        self.bundle = bundle
        self.remaining = bundle.token_budget

    def add(self, kind: str, ref: str, text: str) -> bool:
        """Add one entry (clipped to the budget); report whether it fit whole."""
        if not text:
            return True
        fitted = _fit_entry(
            ContextEntry(kind=kind, ref=ref, text=text), self.remaining
        )
        if fitted is None:
            self.bundle.omitted.append(ref)
            return False
        self.bundle.entries.append(fitted)
        self.remaining -= fitted.approx_tokens
        return not fitted.truncated


def _ordered_refs(supplied: dict[str, str], stack_files: list[str] | None) -> list[str]:
    """Order supplied refs with stack-trace files first, then the rest."""
    ordered: list[str] = []
    for ref in stack_files or []:
        if ref in supplied and ref not in ordered:
            ordered.append(ref)
    for ref in supplied:
        if ref not in ordered:
            ordered.append(ref)
    return ordered


async def compile_jit_bundle(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    work_item_id: uuid.UUID | None = None,
    task_description: str = "",
    file_sources: dict[str, str] | None = None,
    stack_files: list[str] | None = None,
    dod_summary: dict[str, Any] | None = None,
    token_budget: int = DEFAULT_TOKEN_BUDGET,
) -> JITBundle:
    """Compile the minimal context bundle for one task execution.

    Priority order (highest first, assembled within the budget):
    1. learned constraints (hard rules — small and always relevant),
    2. task DoD summary,
    3. interface slices of files named in the stack trace / task,
    4. interface slices of remaining supplied sources.
    """
    bundle = JITBundle(
        work_item_id=work_item_id,
        token_budget=token_budget,
    )
    adder = _BundleAccumulator(bundle)

    # 1. Learned constraints (K01) — hard rules for this project.
    rules = await get_context_constraints(db, project_id)
    if rules:
        adder.add(
            "learned_constraints",
            f"project:{project_id}",
            "\n".join(f"- {r}" for r in rules),
        )

    # 2. Task description / DoD.
    if task_description:
        adder.add("task", f"work_item:{work_item_id}", task_description)
    if dod_summary:
        adder.add("dod_summary", f"work_item:{work_item_id}", str(dod_summary))

    # 3. Stack-trace files first (they define the failure surface).
    supplied = file_sources or {}

    # Unnamed files with no stack: include only if budget allows, else omit.
    for ref in _ordered_refs(supplied, stack_files):
        adder.add(
            "file_interface",
            ref,
            extract_python_interface(supplied[ref]),
        )

    if stack_files:
        adder.add(
            "stack_refs",
            "stack_trace_files",
            "\n".join(f"- {f}" for f in stack_files),
        )

    logger.info(
        "jit bundle compiled for work_item=%s: %d entries, ~%d tokens, %d omitted",
        work_item_id,
        len(bundle.entries),
        bundle.approx_tokens,
        len(bundle.omitted),
    )
    return bundle
