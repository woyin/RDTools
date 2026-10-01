"""JR-A04: live smoke baseline for the configured model.

以进程内 ASGI 方式启动真实应用，连接一次性 SQLite 数据库，用 .env 中
配置的真实模型依次走四条路径：

1. POST /api/v1/ai/chat                    —— 普通补全；
2. POST /api/v1/ai/stream                  —— SSE 流式补全；
3. POST /api/v1/work-items/intake/drafts   —— 需求解析草稿（结构化 JSON）；
4. POST /api/v1/ai/project-reports/drafts  —— 项目报告草稿（不采纳、不写正式报告）。

断言每条路径输出非空且结构合法，并断言用量账本（ai_usage_records）记录的
model 等于配置的模型（而非默认 gpt-5.4）。无凭据时打印 SKIP 并以 0 退出，
因此无凭据的 CI 作业不会因此失败。报告写入 docs/verification/，不包含
密钥与提示词原文。

用法（backend/ 下）：uv run python -m evals.smoke.ai_smoke [--model NAME]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.ai_usage import AIUsageRecord
    from app.models.project import Project
    from app.models.user import User

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_REPORT_DIR = REPO_ROOT / "docs" / "verification"
API = "/api/v1"

# 固定的无敏感信息提示词；报告只记录路径与指标，不回显提示词与输出原文。
CHAT_PROMPT = "用一句话说明什么是回归测试。"
DRAFT_RAW_TEXT = (
    "作为团队管理员，我希望成员登录后能在首页看到待办事项列表，"
    "支持按截止日期排序并一键标记完成，方便每天早上快速安排工作。"
)

_MODEL_MULTI = re.compile(r"[\s,;\[\]\"']")


@dataclass(frozen=True)
class SmokeModelConfig:
    """Resolved model credentials; api_key never enters reports or reprs."""

    api_base: str
    model: str
    api_key: str = field(repr=False)

    @property
    def api_host(self) -> str:
        from urllib.parse import urlsplit

        return urlsplit(self.api_base).netloc


@dataclass
class PathResult:
    name: str
    ok: bool
    http_status: int | None = None
    latency_ms: int = 0
    detail: str = ""


def resolve_model_config(model_arg: str | None) -> SmokeModelConfig | None:
    """Process environment wins over backend/.env then repo .env (JR-A01).

    Returns None when no credentials are present at all (CI skip); raises
    SystemExit with an actionable message for broken credentials.
    """
    from app.core.model_env import resolve_model_env

    resolved = resolve_model_env()
    base, key, model = resolved["api_base"], resolved["api_key"], resolved["model"]
    if not base and not key and not model:
        return None
    if not base or not key or not model:
        print(
            "FAIL: 模型配置不完整，需要 CPA_BASE_URL、CPA_API_KEY、CPA_MODELS "
            "（或对应 RDTOOLS_AI__PROVIDERS__OPENAI__* 配置）",
            file=sys.stderr,
        )
        raise SystemExit(1)
    selected = model_arg or model
    if not selected or _MODEL_MULTI.search(selected):
        print("FAIL: CPA_MODELS 包含多个模型时请用 --model 指定单一模型", file=sys.stderr)
        raise SystemExit(1)
    return SmokeModelConfig(api_base=base.rstrip("/"), model=selected, api_key=key)


def _sse_contents(body: str) -> list[str]:
    """Parse `data: {"content": ...}` lines; returns collected text chunks."""
    chunks: list[str] = []
    for line in body.splitlines():
        if not line.startswith("data: "):
            continue
        payload = line[len("data: "):].strip()
        if payload == "[DONE]":
            break
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        content = event.get("content")
        if isinstance(content, str):
            chunks.append(content)
    return chunks


async def _seed(db_path: Path) -> tuple["User", "Project"]:
    """Create the throwaway schema plus one user and one project."""
    import app.models  # noqa: F401  (register every model on Base.metadata)
    from app.core.database import async_session, init_db
    from app.models.project import Project
    from app.models.user import User

    await init_db()
    async with async_session() as session:
        user = User(
            username="ai-smoke",
            email="ai-smoke@example.test",
        )
        session.add(user)
        await session.flush()
        project = Project(
            name="AI Smoke Project",
            key="SMOKE",
            owner_id=user.id,
        )
        session.add(project)
        await session.flush()
        await session.commit()
        return user, project


async def _call_paths(
    user: "User", project: "Project",
) -> tuple[list[PathResult], list["AIUsageRecord"]]:
    """Exercise the four paths in-process against the real app."""
    import httpx

    from app.core.deps import get_current_user
    from app.main import app

    async def override_user():
        return user

    app.dependency_overrides[get_current_user] = override_user
    results: list[PathResult] = []

    try:
        transport = httpx.ASGITransport(app=app)
        timeout = httpx.Timeout(180.0)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://smoke.test", timeout=timeout,
        ) as client:
            async def post(path: str, **kwargs):
                return await asyncio.wait_for(client.post(path, **kwargs), timeout=180.0)

            # 1. /ai/chat
            started = time.perf_counter()
            try:
                resp = await post(
                    f"{API}/ai/chat",
                    json={"project_id": str(project.id), "messages": [{"role": "user", "content": CHAT_PROMPT}]},
                )
                elapsed = int((time.perf_counter() - started) * 1000)
                content = resp.json().get("content", "") if resp.status_code == 200 else ""
                results.append(PathResult(
                    name="POST /ai/chat",
                    ok=resp.status_code == 200 and bool(content.strip()),
                    http_status=resp.status_code,
                    latency_ms=elapsed,
                    detail="content 非空" if content.strip() else "content 为空",
                ))
            except Exception as exc:  # pragma: no cover - reported verbatim
                results.append(PathResult(
                    name="POST /ai/chat", ok=False,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    detail=f"异常: {type(exc).__name__}",
                ))

            # 2. /ai/stream (SSE)
            started = time.perf_counter()
            try:
                resp = await post(
                    f"{API}/ai/stream",
                    json={"project_id": str(project.id), "messages": [{"role": "user", "content": CHAT_PROMPT}]},
                )
                elapsed = int((time.perf_counter() - started) * 1000)
                chunks = _sse_contents(resp.text) if resp.status_code == 200 else []
                results.append(PathResult(
                    name="POST /ai/stream",
                    ok=resp.status_code == 200
                    and bool("".join(chunks).strip()),
                    http_status=resp.status_code,
                    latency_ms=elapsed,
                    detail=f"SSE 分片 {len(chunks)} 个" if chunks else "无有效分片",
                ))
            except Exception as exc:  # pragma: no cover
                results.append(PathResult(
                    name="POST /ai/stream", ok=False,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    detail=f"异常: {type(exc).__name__}",
                ))

            # 3. 需求解析草稿（结构化 JSON，持久化 AIDraft）
            started = time.perf_counter()
            try:
                resp = await post(
                    f"{API}/work-items/intake/drafts",
                    json={"project_id": str(project.id), "raw_text": DRAFT_RAW_TEXT},
                )
                elapsed = int((time.perf_counter() - started) * 1000)
                body = resp.json() if resp.status_code == 201 else {}
                structured = isinstance(body.get("payload"), dict)
                results.append(PathResult(
                    name="POST /work-items/intake/drafts",
                    ok=resp.status_code == 201
                    and bool(body.get("id")) and structured,
                    http_status=resp.status_code,
                    latency_ms=elapsed,
                    detail="草稿已持久化且 payload 为结构化对象"
                    if structured else "草稿缺失或 payload 非结构化",
                ))
            except Exception as exc:  # pragma: no cover
                results.append(PathResult(
                    name="POST /work-items/intake/drafts", ok=False,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    detail=f"异常: {type(exc).__name__}",
                ))

            # 4. 项目报告草稿：仅生成，不采纳。
            started = time.perf_counter()
            try:
                today = datetime.now(timezone.utc).date().isoformat()
                resp = await post(f"{API}/ai/project-reports/drafts", json={
                    "project_id": str(project.id), "report_type": "daily",
                    "date_from": today, "date_to": today,
                })
                elapsed = int((time.perf_counter() - started) * 1000)
                body = resp.json() if resp.status_code == 200 else {}
                payload = body.get("payload") if isinstance(body, dict) else None
                structured = bool(body.get("id")) and isinstance(payload, dict) and isinstance(payload.get("narrative"), dict)
                results.append(PathResult(
                    name="POST /ai/project-reports/drafts",
                    ok=resp.status_code == 200 and structured,
                    http_status=resp.status_code,
                    latency_ms=elapsed,
                    detail="结构化报告草稿已持久化" if structured else "缺少草稿或 narrative",
                ))
            except Exception as exc:  # pragma: no cover
                results.append(PathResult(
                    name="POST /ai/project-reports/drafts", ok=False,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    detail=f"异常: {type(exc).__name__}",
                ))
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    from app.core.database import async_session
    from app.models.ai_usage import AIUsageRecord
    from sqlalchemy import select

    async with async_session() as session:
        rows = (await session.execute(select(AIUsageRecord))).scalars().all()
    return results, list(rows)


def _write_report(
    cfg: SmokeModelConfig, results: list[PathResult],
    rows: list["AIUsageRecord"], report_path: Path,
) -> None:
    """Markdown report with per-path metrics and ledger model assertions.

    Never includes the API key, request payloads, or model output text.
    """
    now = datetime.now(timezone.utc)
    lines = [
        "# AI 冒烟基线报告（JR-A04）",
        "",
        f"- 运行时间（UTC）: {now:%Y-%m-%d %H:%M:%S}",
        f"- 模型: `{cfg.model}`",
        f"- 端点主机: `{cfg.api_host}`",
        "",
        "## 路径结果",
        "",
        "| 路径 | HTTP | 延迟(ms) | 结构合法 | 说明 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in results:
        status = r.http_status if r.http_status is not None else "-"
        lines.append(
            f"| {r.name} | {status} | {r.latency_ms} | {'是' if r.ok else '否'} "
            f"| {r.detail} |"
        )
    lines += [
        "",
        "## 用量账本",
        "",
        f"- 记录数: {len(rows)}",
        "- 每条记录: task_type / model / prompt+completion tokens / latency(ms)",
        "",
        "| task_type | model | prompt | completion | total | latency(ms) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            f"| {row.task_type} | `{row.model}` | {row.prompt_tokens or 0} "
            f"| {row.completion_tokens or 0} | {row.total_tokens or 0} "
            f"| {row.latency_ms or 0} |"
        )
    ledger_models = {row.model for row in rows}
    ledger_ok = bool(rows) and ledger_models == {cfg.model}
    lines += [
        "",
        f"- 账本模型 == 配置模型: {'是' if ledger_ok else '否'}"
        f"（账本取值: {sorted(ledger_models) or '无'}）",
        "",
        "说明：临时 SQLite 数据库在运行后销毁；本报告不含密钥与提示词原文。",
        "",
    ]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


async def run(cfg: SmokeModelConfig, report_path: Path) -> int:
    """Boot the app against a throwaway SQLite file and run all paths."""
    tmp_dir = tempfile.mkdtemp(prefix="rdtools-ai-smoke-")
    db_path = Path(tmp_dir) / "smoke.db"
    # 必须在导入 app.* 之前设置：app.core.database 在模块导入时读取 Settings。
    os.environ["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{db_path}"
    os.environ["RDTOOLS_AI__DEFAULT_PROVIDER"] = "openai"
    os.environ["RDTOOLS_AI__STUB_RESPONSES"] = "false"
    os.environ["RDTOOLS_AI__PROVIDERS__OPENAI__API_BASE"] = cfg.api_base
    os.environ["RDTOOLS_AI__PROVIDERS__OPENAI__API_KEY"] = cfg.api_key
    os.environ["RDTOOLS_AI__PROVIDERS__OPENAI__MODEL"] = cfg.model

    try:
        user, project = await _seed(db_path)
        results, rows = await _call_paths(user, project)
        _write_report(cfg, results, rows, report_path)
        paths_ok = all(r.ok for r in results) and len(results) == 4
        ledger_models = {row.model for row in rows}
        ledger_ok = bool(rows) and ledger_models == {cfg.model}
        if not paths_ok or not ledger_ok:
            print(
                "FAIL: " + (
                    f"路径结果 {[r.name for r in results if not r.ok]} 未通过；"
                    if not paths_ok else ""
                ) + (
                    f"用量账本模型 {sorted(ledger_models)} != 配置模型 {cfg.model}"
                    if not ledger_ok else ""
                ),
                file=sys.stderr,
            )
            return 1
        print(f"PASS: 4/4 路径通过，报告已写入 {report_path}")
        return 0
    finally:
        from app.core.database import engine

        await engine.dispose()
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="JR-A04 真实模型冒烟基线")
    parser.add_argument("--model", default=None, help="CPA_MODELS 多值时指定单一模型")
    parser.add_argument(
        "--report", default=None, help="报告输出路径（默认 docs/verification/<日期>-ai-smoke.md）",
    )
    args = parser.parse_args()

    cfg = resolve_model_config(args.model)
    if cfg is None:
        print("SKIP: 未检测到模型凭据（CPA_BASE_URL/CPA_API_KEY/CPA_MODELS）")
        return 0
    today = datetime.now(timezone.utc).date()
    report = Path(args.report) if args.report else DEFAULT_REPORT_DIR / f"{today}-ai-smoke.md"
    return asyncio.run(run(cfg, report))


if __name__ == "__main__":
    raise SystemExit(main())
