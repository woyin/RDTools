"""Reproduce the 502 ai_invalid_project_report_narrative on 10- and 50-item projects.

R6-R01: the report draft route anchors the model narrative to deterministic
metrics. This probe reproduces the failure with real model calls and prints the
raw model payload so the root cause can be argued from data, not guessed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from evals.artifacts import timestamped_prefix
from evals.smoke.ai_smoke import API, _seed


async def _seed_items(db_path: Path, count: int) -> None:
    """Add ``count`` visible work items (and activity) to the throwaway project."""
    import app.models  # noqa: F401
    from app.core.database import init_db
    from app.models.work_item import WorkItem

    await init_db()
    from app.core.database import async_session

    async with async_session() as session:
        from app.models.project import Project
        from sqlalchemy import select

        project = (await session.scalars(select(Project))).one()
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


async def run(label: str, counts: list[int], spacing: float = 0.0) -> None:
    tmp = tempfile.TemporaryDirectory(prefix="rdtools-report-repro-")
    os.environ["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{tmp.name}/probe.db"
    from app.core.config import get_settings
    from app.core.deps import get_current_user
    from app.core.database import engine
    from app.main import app

    assert get_settings().ai.draft_timeout_seconds == 60, "Remove timeout overrides"
    user, project = await _seed(Path(tmp.name) / "probe.db")

    async def current_user():
        return user

    app.dependency_overrides[get_current_user] = current_user
    rows: list[dict] = []
    captured: dict = {}
    original = httpx.AsyncHTTPTransport.handle_async_request

    async def measured(self, request):
        if request.url.path.endswith("/chat/completions"):
            payload = json.loads(request.content)
            response = await original(self, request)
            body = b""
            async for part in response.stream:
                body += part
            response.stream = httpx.ByteStream(body)
            try:
                envelope = json.loads(body)
                data = envelope.get("data", envelope)
                content = data["choices"][0]["message"].get("content")
            except (ValueError, KeyError, IndexError):
                content = None
            item_count = 0
            for message in payload.get("messages", []):
                try:
                    parsed = json.loads(message.get("content", ""))
                    if isinstance(parsed, dict):
                        item_count += len(parsed.get("citation_reference_items", []))
                        item_count += int(parsed.get("aggregate_metrics", {}).get("visible_work_item_count", 0))
                except ValueError:
                    pass
            captured.update(
                item_count=item_count,
                max_tokens=payload.get("max_tokens"),
                input_characters=sum(len(m.get("content", "")) for m in payload.get("messages", [])),
                raw_content=content,
            )
            return response
        return await original(self, request)

    httpx.AsyncHTTPTransport.handle_async_request = measured
    prefix = timestamped_prefix(f"report-repro-{label}")
    output = prefix.with_suffix(".json")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://probe.test") as client:
            today = datetime.now(timezone.utc).date().isoformat()
            # Warm the gateway before measuring: a cold upstream has been observed
            # to wedge the first request(s) until the caller's own timeout fires,
            # which would otherwise be recorded as a report-draft failure.
            await client.post(API + "/ai/project-reports/drafts", json={
                "project_id": str(project.id),
                "report_type": "daily",
                "date_from": today,
                "date_to": today,
            })
            for count in counts:
                await _seed_items(Path(tmp.name) / "probe.db", count)
                for report_type in ("daily", "weekly"):
                    for sample in range(5):
                        captured.clear()
                        started = time.perf_counter()
                        response = await client.post(API + "/ai/project-reports/drafts", json={
                            "project_id": str(project.id),
                            "report_type": report_type,
                            "date_from": today,
                            "date_to": today,
                        })
                        total = time.perf_counter() - started
                        row = {
                            "items": count,
                            "report_type": report_type,
                            "sample": sample + 1,
                            "status": response.status_code,
                            "seconds": round(total, 3),
                            "detail": response.json() if response.status_code >= 400 else None,
                            "calls": dict(captured),
                        }
                        rows.append(row)
                        output.parent.mkdir(parents=True, exist_ok=True)
                        output.write_text(json.dumps(
                            {"label": label, "model": get_settings().ai.providers.openai.model, "samples": rows},
                            ensure_ascii=False, indent=2,
                        ))
                        print(json.dumps({
                            "items": count, "type": report_type, "sample": sample + 1,
                            "status": response.status_code, "seconds": round(total, 2),
                            "detail": row["detail"], "items_sent": captured.get("item_count"),
                        }, ensure_ascii=False), flush=True)
                        if spacing:
                            await asyncio.sleep(spacing)
    finally:
        httpx.AsyncHTTPTransport.handle_async_request = original
        app.dependency_overrides.pop(get_current_user, None)
        await engine.dispose()
        tmp.cleanup()
    print(f"ARTIFACT {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("--counts", type=int, nargs="+", default=[10, 50])
    parser.add_argument("--spacing", type=float, default=0.0)
    args = parser.parse_args()
    asyncio.run(run(args.label, args.counts, args.spacing))
