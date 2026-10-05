"""Measure real draft routes without changing product timeouts or model options."""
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
from evals.smoke.ai_smoke import API, DRAFT_RAW_TEXT, _seed


async def run(label: str) -> None:
    tmp = tempfile.TemporaryDirectory(prefix="rdtools-latency-")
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
    rows = []
    calls = []
    original = httpx.AsyncHTTPTransport.handle_async_request

    class MeasuredStream(httpx.AsyncByteStream):
        def __init__(self, stream, row):
            self.stream, self.row = stream, row
            self.parts = []

        async def __aiter__(self):
            async for part in self.stream:
                if self.row["first_byte_seconds"] is None:
                    self.row["first_byte_seconds"] = time.perf_counter() - self.row.pop("started")
                self.parts.append(part)
                yield part

        async def aclose(self):
            await self.stream.aclose()
            try:
                body = json.loads(b"".join(self.parts))
                body = body.get("data", body)
                usage = body.get("usage", {})
                self.row.update(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"), reasoning_tokens=usage.get("completion_tokens_details", {}).get("reasoning_tokens"))
            except (ValueError, AttributeError):
                pass

    async def measured(self, request):
        if request.url.path.endswith("/chat/completions"):
            payload = json.loads(request.content)
            item_count = 0
            for message in payload.get("messages", []):
                try:
                    content = json.loads(message.get("content", ""))
                    if isinstance(content, dict):
                        item_count += len(content.get("visible_work_items", []))
                except ValueError:
                    pass
            row = {"started": time.perf_counter(), "first_byte_seconds": None, "input_tokens": None, "output_tokens": None, "reasoning_tokens": None, "item_count": item_count, "input_characters": sum(len(m.get("content", "")) for m in payload.get("messages", [])), "max_tokens": payload.get("max_tokens"), "reasoning_effort": payload.get("reasoning_effort")}
            calls.append(row)
            response = await original(self, request)
            response.stream = MeasuredStream(response.stream, row)
            return response
        return await original(self, request)

    httpx.AsyncHTTPTransport.handle_async_request = measured
    prefix = timestamped_prefix(f"latency-{label}")
    output = prefix.with_suffix(".json")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://probe.test") as client:
            today = datetime.now(timezone.utc).date().isoformat()
            for path, payload in [("/ai/project-reports/drafts", {"project_id": str(project.id), "report_type": "daily", "date_from": today, "date_to": today}), ("/work-items/intake/drafts", {"project_id": str(project.id), "raw_text": DRAFT_RAW_TEXT})]:
                for index in range(10):
                    calls.clear()
                    started = time.perf_counter()
                    response = await client.post(API + path, json=payload)
                    for call in calls:
                        call.pop("started", None)
                    row = {"path": path, "sample": index + 1, "status": response.status_code, "total_seconds": time.perf_counter() - started, "calls": list(calls)}
                    rows.append(row)
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_text(json.dumps({"label": label, "model": get_settings().ai.providers.openai.model, "samples": rows}, indent=2))
                    print(json.dumps(row), flush=True)
    finally:
        httpx.AsyncHTTPTransport.handle_async_request = original
        app.dependency_overrides.pop(get_current_user, None)
        await engine.dispose()
        tmp.cleanup()
    print(f"ARTIFACT {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    asyncio.run(run(parser.parse_args().label))
