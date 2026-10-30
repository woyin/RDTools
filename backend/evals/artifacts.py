"""Filesystem policy for generated evaluation evidence."""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_ARTIFACTS_DIR = REPO_ROOT / "eval-artifacts"


def require_artifact_path(path: Path) -> Path:
    """Resolve an output path and reject locations tracked by the repository."""
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(EVAL_ARTIFACTS_DIR.resolve())
    except ValueError as exc:
        raise ValueError("Evaluation outputs must be written under eval-artifacts/") from exc
    return resolved


def existing_artifact(relative: str) -> Path | None:
    """Return a saved artifact path, or None when this checkout has no copy.

    Artifacts under eval-artifacts/ are intentionally not version-controlled,
    so a fresh clone and CI cannot replay them. Callers skip instead of failing.
    """

    path = EVAL_ARTIFACTS_DIR / relative
    return path if path.is_file() else None


def timestamped_prefix(name: str) -> Path:
    """Return a unique timestamped report prefix under eval-artifacts/."""
    from datetime import UTC, datetime
    from uuid import uuid4

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return EVAL_ARTIFACTS_DIR / f"{name}-{stamp}-{uuid4().hex[:8]}"
