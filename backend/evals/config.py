"""Read only model settings; never source dotenv or load its database settings."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values


class EvalConfigError(ValueError):
    """An actionable, credential-free configuration error."""


@dataclass(frozen=True)
class ModelConfig:
    api_base: str
    model: str
    api_key: str = field(repr=False)

    @property
    def endpoint_host(self) -> str:
        return urlsplit(self.api_base).hostname or ""


def load_model_config(
    path: Path, *, environ: dict[str, str] | None = None, model: str | None = None,
) -> ModelConfig:
    """Process environment wins over file; native names win over CPA aliases.

    No interpolation/shell evaluation, and no secret-bearing URL is accepted.
    A multi-model CPA_MODELS value needs an explicit --model selection.
    """
    env = os.environ if environ is None else environ
    file_values = dotenv_values(path, interpolate=False) if path.is_file() else {}
    prefix = "RDTOOLS_AI__PROVIDERS__OPENAI__"

    def choose(native: str, alias: str) -> str:
        for source in (env, file_values):
            for name in (prefix + native, alias):
                value = source.get(name)
                if value is not None:
                    return value.strip()
        return ""

    base, key = choose("API_BASE", "CPA_BASE_URL"), choose("API_KEY", "CPA_API_KEY")
    selected = model or choose("MODEL", "CPA_MODELS")
    if not base or not key or not selected:
        raise EvalConfigError("需要 CPA_BASE_URL、CPA_API_KEY、CPA_MODELS，或对应 RDTOOLS 配置")
    if re.search(r"[\s,;\[\]\"']", selected):
        raise EvalConfigError("模型必须为单个标识；多个 CPA_MODELS 请用 --model 指定")
    url = urlsplit(base)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username
            or url.password or url.query or url.fragment):
        raise EvalConfigError("BASE URL 必须为无凭据、查询参数或 fragment 的 HTTP(S) 地址")
    if url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise EvalConfigError("远程模型端点必须使用 HTTPS")
    return ModelConfig(api_base=base.rstrip("/"), api_key=key, model=selected)
