"""Minimal streamed gateway control; never modifies product configuration."""
import asyncio
import json
import time

import httpx

from evals.artifacts import timestamped_prefix
from evals.smoke.ai_smoke import resolve_model_config


async def run():
    cfg = resolve_model_config()
    assert cfg is not None
    rows = []
    output = timestamped_prefix("gateway-latency-control").with_suffix(".json")
    async with httpx.AsyncClient(timeout=60) as client:
        for index in range(10):
            started = time.perf_counter()
            row = {"sample": index + 1, "first_byte_seconds": None, "first_content_seconds": None, "usage": None, "error": None}
            try:
                async with client.stream("POST", cfg.api_base + "/chat/completions", headers={"Authorization": "Bearer " + cfg.api_key}, json={"model": cfg.model, "messages": [{"role": "user", "content": "Reply only OK."}], "max_tokens": 16, "reasoning_effort": "low", "stream": True, "stream_options": {"include_usage": True}}) as response:
                    row["status"] = response.status_code
                    async for line in response.aiter_lines():
                        if line and row["first_byte_seconds"] is None:
                            row["first_byte_seconds"] = time.perf_counter() - started
                        if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                            continue
                        try:
                            chunk = json.loads(line[5:].strip())
                            if chunk.get("usage"):
                                row["usage"] = chunk["usage"]
                            if any(c.get("delta", {}).get("content") for c in chunk.get("choices", [])) and row["first_content_seconds"] is None:
                                row["first_content_seconds"] = time.perf_counter() - started
                        except ValueError:
                            pass
            except httpx.HTTPError as exc:
                row["error"] = type(exc).__name__
            row["total_seconds"] = time.perf_counter() - started
            rows.append(row)
            output.write_text(json.dumps({"model": cfg.model, "input": "Reply only OK.", "max_tokens": 16, "reasoning_effort": "low", "samples": rows}, indent=2))
            print(json.dumps(row), flush=True)
    print(f"ARTIFACT {output}")


if __name__ == "__main__":
    asyncio.run(run())
