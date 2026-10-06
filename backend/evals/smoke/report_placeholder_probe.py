"""Diagnose the residual report-narrative rejections and the repair prompt.

Captures the raw model text for several report shapes and reports, for each
attempt, whether the placeholder validation accepts it and — when it does not —
which rule fired and what the offending snippet was. This is how the R8-R01 fix
was steered: the interesting output is the *text the model actually writes*, not
the pass/fail, because the fix has to be a design change (teach the model to use
placeholders), not a looser validator.

Usage:
    backend/.venv/bin/python backend/evals/smoke/report_placeholder_probe.py \
        [--count 50] [--samples 3] [--label r9diag]
Writes eval-artifacts/<label>-<ts>-<hash>.json via the artifact helper.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from evals.smoke.ai_smoke import _seed

DIGITS = re.compile(r"[0-9０-９]")
DATE_LITERAL = re.compile(r"\d{4}[-/年]")
NUMERAL = re.compile(r"[〇零一二三四五六七八九十百千万亿两]")
PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
SECTIONS = ("highlights", "risks", "next_steps")


def narrative_texts(narrative: dict[str, Any]) -> list[str]:
    texts = [str(narrative.get("summary") or "")]
    for section in SECTIONS:
        for entry in narrative.get(section) or []:
            if isinstance(entry, dict):
                texts.append(str(entry.get("text") or ""))
    return texts


def classify(text: str, values: dict[str, Any]) -> list[str]:
    """Reproduce the validator's rejection reasons for one text field."""
    reasons: list[str] = []
    residual = text
    for match in PLACEHOLDER.finditer(text):
        key = match.group(1).strip()
        if key not in values:
            reasons.append(f"unknown_placeholder:{key}")
    residual = PLACEHOLDER.sub(" ", text)
    digit = DIGITS.search(residual)
    if digit:
        reasons.append(f"digit:{residual[max(0, digit.start() - 12):digit.start() + 12]!r}")
    if DATE_LITERAL.search(residual):
        reasons.append("date_literal")
    numeral = NUMERAL.search(residual)
    if numeral:
        reasons.append(f"numeral:{residual[max(0, numeral.start() - 12):numeral.start() + 12]!r}")
    return reasons


async def main(count: int, samples: int, label: str, report_type: str) -> None:
    tmp = tempfile.TemporaryDirectory(prefix="rdtools-placeholder-probe-")
    os.environ["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{tmp.name}/probe.db"
    from app.ai.report_drafts import (
        REPORT_NARRATIVE_SYSTEM_PROMPT,
        narrative_placeholder_values,
        report_narrative_prompt,
        visible_report_references,
    )
    from app.core.config import get_settings
    from app.core.database import async_session, engine, init_db
    from app.models.work_item import WorkItem
    from app.reports.management import build_project_management_report
    from evals.artifacts import timestamped_prefix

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
                owner_id=user.id,
                start_date=date.today() - timedelta(days=index % 10),
                due_date=date.today() + timedelta(days=index % 7),
            ))
        await session.commit()
        report = await build_project_management_report(
            session, project_id=project.id, user=user,
            date_from=date.today(), date_to=date.today(), as_of=date.today(),
        )
        references = await visible_report_references(session, user=user, project_id=project.id)
    metrics = report.model_dump(mode="json")
    date_from = date.today().isoformat()
    values = narrative_placeholder_values(
        report_type=report_type, date_from=date_from, date_to=date_from,
        as_of=date_from, metrics=metrics, activity_events=[],
    )
    prompt = report_narrative_prompt(
        report_type=report_type, date_from=date_from, date_to=date_from,
        metrics=metrics, references=references, activity_events=[],
    )
    # The interesting measurement is the repair turn: the first attempt is allowed
    # to be rejected, and this is what the model does with the reason.
    repair_prompt = report_narrative_prompt(
        report_type=report_type, date_from=date_from, date_to=date_from,
        metrics=metrics, references=references, activity_events=[],
        repair="生成内容包含未经核实的数字（“一项”），已拒绝",
    )

    samples_out: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=30.0)) as client:
        for index in range(samples):
            body = {
                "model": settings.model,
                "messages": [
                    {
                        "role": "system",
                        "content": REPORT_NARRATIVE_SYSTEM_PROMPT,
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            prompt if index % 2 == 0 else repair_prompt, ensure_ascii=False
                        ),
                    },
                ],
                "temperature": 0.2,
                "max_tokens": 1200,
                "reasoning_effort": "low",
            }
            response = await client.post(
                settings.api_base.rstrip("/") + "/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {settings.api_key}"},
            )
            raw = response.text
            entry: dict[str, Any] = {
                "sample": index,
                "turn": "initial" if index % 2 == 0 else "repair",
                "status": response.status_code,
                "raw": raw[:4000],
            }
            content = ""
            try:
                payload = response.json()
                choices = payload.get("choices") or (payload.get("data") or {}).get("choices") or []
                content = choices[0]["message"]["content"] if choices else ""
            except Exception as exc:  # noqa: BLE001
                entry["parse_error"] = f"{type(exc).__name__}: {exc}"
            entry["content"] = content[:3000]
            try:
                cleaned = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
                narrative = json.loads(cleaned)
            except Exception as exc:  # noqa: BLE001
                entry["json_error"] = f"{type(exc).__name__}: {exc}"
                samples_out.append(entry)
                continue
            entry["reasons"] = {
                text[:60]: classify(text, values) for text in narrative_texts(narrative)
            }
            samples_out.append(entry)
            print(f"[{index}] status={entry['status']} "
                  f"bad={sum(1 for r in entry['reasons'].values() if r)}", flush=True)

    path = timestamped_prefix(label).with_suffix(".json")
    path.write_text(json.dumps(
        {
            "model": settings.model,
            "count": count,
            "report_type": report_type,
            "placeholder_keys": sorted(values),
            "prompt": prompt,
            "samples": samples_out,
        },
        ensure_ascii=False,
        indent=1,
    ))
    print(f"evidence: {path} ({path.stat().st_size} bytes)")
    await engine.dispose()
    tmp.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--label", default="r9diag")
    parser.add_argument("--type", default="daily")
    args = parser.parse_args()
    asyncio.run(main(args.count, args.samples, args.label, args.type))
