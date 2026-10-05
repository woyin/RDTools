"""Raw gateway probe: post the real report prompt and print the raw upstream reply.

Bypasses the provider so the HTTP status, response headers and body are visible.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

import httpx

from evals.smoke.ai_smoke import _seed


async def main(count: int, report_type: str) -> None:
    tmp = tempfile.TemporaryDirectory(prefix="rdtools-gateway-probe-")
    os.environ["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{tmp.name}/probe.db"
    from datetime import date

    from app.ai.report_drafts import report_narrative_prompt, visible_report_references
    from app.core.config import get_settings
    from app.core.database import async_session, engine, init_db
    from app.models.work_item import WorkItem
    from app.reports.management import build_project_management_report

    user, project = await _seed(Path(tmp.name) / "probe.db")
    settings = get_settings().ai.providers.openai
    await init_db()
    async with async_session() as session:
        for index in range(count):
            session.add(WorkItem(
                project_id=project.id,
                title=f"事项 {index + 1}：模块重构与回归验证",
                description=f"第 {index + 1} 项的详细描述，包含验收要点与边界情况。",
                type="requirement" if index % 2 == 0 else "bug",
                status="in_progress" if index % 3 else "todo",
                priority=["high", "medium", "low"][index % 3],
            ))
        await session.commit()
        report = await build_project_management_report(
            session, project_id=project.id, user=user,
            date_from=date.today(), date_to=date.today(), as_of=date.today(),
        )
        references = await visible_report_references(session, user=user, project_id=project.id)
    prompt = report_narrative_prompt(
        report_type=report_type, date_from=date.today().isoformat(),
        date_to=date.today().isoformat(), metrics=report.model_dump(mode="json"),
        references=references, activity_events=[],
    )
    body = {
        "model": settings.model,
        "messages": [
            {"role": "system", "content": "你是项目报告编辑。只输出符合给定结构的 JSON。"},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ],
        "temperature": 0.2,
        "max_tokens": 1200,
        "reasoning_effort": "low",
    }
    url = settings.api_base.rstrip("/") + "/chat/completions"
    print(json.dumps({
        "url": url, "model": settings.model, "count": count,
        "prompt_chars": len(body["messages"][1]["content"]),
    }, ensure_ascii=False), flush=True)
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=30.0)) as client:
        response = await client.post(url, json=body, headers={
            "Authorization": f"Bearer {settings.api_key}",
            "Content-Type": "application/json",
        })
    elapsed = time.perf_counter() - started
    print(json.dumps({
        "status": response.status_code,
        "seconds": round(elapsed, 2),
        "request_id": response.headers.get("x-request-id") or response.headers.get("cf-ray"),
        "body_head": response.text[:800],
    }, ensure_ascii=False), flush=True)
    await engine.dispose()
    tmp.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--type", default="daily")
    args = parser.parse_args()
    asyncio.run(main(args.count, args.type))
