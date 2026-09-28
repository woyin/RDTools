"""Resolve model-provider settings from the process env and dotenv files.

Single source of truth for the CPA_* alias rules, shared by
``app.core.config.Settings`` (local development convenience) and
``evals.config`` (opt-in live evaluations). Pure functions: the only
filesystem access is reading the two well-known dotenv locations, and
that can be switched off entirely for tests (JR-A01) by setting
``RDTOOLS_DOTENV_DISABLED=1`` — test outcomes must never depend on the
developer's local secrets or trigger real provider calls.

Precedence (highest first): process environment > backend/.env >
repository root .env. Within one source the native
``RDTOOLS_AI__PROVIDERS__OPENAI__*`` names beat the CPA_* aliases.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values

NATIVE_PREFIX = "RDTOOLS_AI__PROVIDERS__OPENAI__"

# (native suffix, CPA alias) for each model setting.
_MODEL_ALIASES: tuple[tuple[str, str], ...] = (
    ("API_BASE", "CPA_BASE_URL"),
    ("API_KEY", "CPA_API_KEY"),
    ("MODEL", "CPA_MODELS"),
)

_MULTI_MODEL_PATTERN = re.compile(r"[\s,;\[\]\"']")


class ModelEnvError(ValueError):
    """An actionable, credential-free model-environment error."""


def backend_dir() -> Path:
    """The backend package root, independent of the current directory."""
    return Path(__file__).resolve().parent.parent.parent


def repo_root() -> Path:
    """The repository root (backend's parent), independent of cwd."""
    return backend_dir().parent


def default_dotenv_paths() -> tuple[Path, ...]:
    """Well-known dotenv locations: backend/.env first, then repo root .env."""
    return (backend_dir() / ".env", repo_root() / ".env")


def dotenv_disabled(environ: Mapping[str, str]) -> bool:
    """True when dotenv reading is switched off (tests, CI)."""
    return environ.get("RDTOOLS_DOTENV_DISABLED", "").strip().lower() in {
        "1", "true", "yes",
    }


def _read_dotenv(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    return {
        key: value for key, value in dotenv_values(path, interpolate=False).items()
        if value is not None
    }


def resolve_model_env(
    environ: Mapping[str, str] | None = None,
    paths: tuple[Path, ...] | None = None,
) -> dict[str, str]:
    """Resolve api_base/api_key/model with the documented precedence.

    Empty values are skipped (a source never masks a lower one with an
    empty string). Values are stripped; credentials are never logged and
    never appear in errors.
    """
    env = os.environ if environ is None else environ
    sources: list[Mapping[str, str]] = [env]
    if not dotenv_disabled(env):
        sources.extend(
            _read_dotenv(path) for path in (paths if paths is not None else default_dotenv_paths())
        )
    resolved: dict[str, str] = {}
    for native, alias in _MODEL_ALIASES:
        value = ""
        for source in sources:
            for name in (NATIVE_PREFIX + native, alias):
                candidate = source.get(name)
                if candidate is not None and candidate.strip():
                    value = candidate.strip()
                    break
            if value:
                break
        resolved[native.lower()] = value
    return resolved


def require_single_model(model: str) -> str:
    """Reject multi-model CPA_MODELS with an actionable, key-free error."""
    if _MULTI_MODEL_PATTERN.search(model):
        raise ModelEnvError(
            "模型配置包含多个值；请用 RDTOOLS_AI__PROVIDERS__OPENAI__MODEL 指定单个模型"
            "（或运行评测时使用 --model）"
        )
    return model
