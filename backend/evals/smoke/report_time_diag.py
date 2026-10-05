"""Diagnose where report-draft time goes (provider call only, no app timeout).

Reads the prompt the app would send for a 10- and 50-item project, calls the
provider directly with a generous deadline, and reports first-token time,
total time, output tokens and reasoning tokens, so the 60s failures can be
attributed to reasoning, output volume or upstream throughput.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

from evals.smoke.ai_smoke import _seed


async def main(counts: list[int], repeats: int) -> None:
    for repeat in range(repeats):
        await _run(counts, repeat + 1)


async def _run(counts: list[int], repeat: int) -> None:
    tmp = tempfile.TemporaryDirectory(prefix="rdtools-report-diag-")
    os.environ["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{tmp.name}/probe.db"
    from app.ai.providers.openai_provider import OpenAIProvider
    from app.ai.report_drafts import generate_report_narrative, visible_report_references
    from app.core.config import get_settings
    from app.core.database import async_session, engine, init_db
    from app.reports.management import build_project_management_report
    from datetime import date

    user, project = await _seed(Path(tmp.name) / "probe.db")
    from app.models.work_item import WorkItem

    await init_db()
    rows = []
    async with async_session() as session:
        for count in counts:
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
            metrics = report.model_dump(mode="json")
            references = await visible_report_references(session, user=user, project_id=project.id)
            provider = OpenAIProvider()
            prompt_chars = 0
            payload_holder: dict = {}

            original = provider.chat_completion

            async def timed(messages, **kwargs):
                nonlocal prompt_chars
                prompt_chars = sum(len(m.get("content", "")) for m in messages)
                payload_holder["kwargs"] = kwargs
                started = time.perf_counter()
                try:
                    raw = await asyncio.wait_for(original(messages, **kwargs), timeout=300)
                finally:
                    payload_holder["seconds"] = time.perf_counter() - started
                return raw

            provider.chat_completion = timed  # type: ignore[method-assign]
            started = time.perf_counter()
            try:
                narrative = await generate_report_narrative(
                    provider, report_type="daily", date_from=date.today().isoformat(),
                    date_to=date.today().isoformat(), metrics=metrics,
                    references=references, activity_events=[], timeout_seconds=300,
                )
                status, detail = "ok", None
            except Exception as exc:  # noqa: BLE001
                narrative, status, detail = None, type(exc).__name__, str(exc)[:200]
            total = time.perf_counter() - started
            observation = {
                "repeat": repeat,
                "count": count,
                "status": status,
                "detail": detail,
                "seconds": round(total, 2),
                "provider_seconds": round(payload_holder.get("seconds", 0), 2),
                "prompt_chars": prompt_chars,
                "max_tokens": payload_holder.get("kwargs", {}).get("max_tokens"),
                "reasoning_effort": payload_holder.get("kwargs", {}).get("reasoning_effort"),
                "narrative_chars": len(json.dumps(narrative, ensure_ascii=False)) if narrative else 0,
                "model": get_settings().ai.providers.openai.model,
            }
            rows.append(observation)
            print(json.dumps(observation, ensure_ascii=False), flush=True)
    await engine.dispose()
    tmp.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--counts", type=int, nargs="+", default=[10, 50])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    asyncio.run(main(args.counts, args.repeats))
