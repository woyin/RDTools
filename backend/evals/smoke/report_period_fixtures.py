"""Provision the frozen period matrix for the JR-AI08 R8-R01 regression.

The regression's period matrix is frozen, so its fixture data must be frozen too.
This script writes, on the two trial projects:

* one story item dated inside every daily period of the matrix, and two items
  (period start / period end) inside every weekly period, so the cross-month and
  cross-year weeks hold real work;
* deliberately nothing for the matrix's designated empty periods (the year-start
  day and the oldest week), so the "no activity at all" coverage is genuine;
* one item with no dates, so ``unplanned_item_count`` > 0;
* time logs on the last three weeks of workdays, so ``work_hours.actual_hours``
  and ``daily_actual`` are non-zero and vary between periods.

It is idempotent: every row it creates is remembered in
``eval-artifacts/period-fixtures-state.json`` and skipped on a second run. It has
no database access and no fixtures of its own — writes go through the public API,
with 429 backoff because the trial stack rate-limits by IP.

Usage:
    backend/.venv/bin/python backend/evals/smoke/report_period_fixtures.py [--apply]
Without ``--apply`` it prints the plan and changes nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from typing import Any

#: The carry-all item's deadline; every time log is logged against it, so worked
#: hours roll up exactly where the fixture expects them (see plan_rows).
CARRY_ALL_DAY = date(2026, 10, 6)
DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: The fixture prefix carries no digit: "R9" would be a bare number in a title,
#: which is exactly what the model is forbidden to copy into the narrative.
FIXTURE_PREFIX = "回归"
WEEK_NUMBER = re.compile(r"_\d+")


def clean_fixture_title(title: str) -> str | None:
    """Return the digit-free form of a fixture title, or None when it has none.

    Titles are the one place the model can pick up a verifiable number it is not
    allowed to write, so the fixtures must not contain any — including in their
    prefix (an earlier pass used "R9 "). This also migrates titles left over from
    that pass, which embedded dates and pin numbers.
    """
    if "每日交付" in title:
        return f"{FIXTURE_PREFIX}每日交付"
    if "未排期" in title:
        return f"{FIXTURE_PREFIX}未排期事项"
    if "日报事项" in title:
        return f"{FIXTURE_PREFIX}日报事项"
    if "事项" in title:
        # Titles rewritten by an earlier migration pass ("R9 事项 older_day").
        return f"{FIXTURE_PREFIX}事项"
    if "周报事项" in title:
        match = re.search(r"(start|end)\s*$", title)
        suffix = match.group(1) if match else "start"
        label = re.search(r"周报事项\s+(\S+)", title)
        base = WEEK_NUMBER.sub("", label.group(1)) if label else "week"
        return f"{FIXTURE_PREFIX}周报事项 {base} {suffix}"
    return None
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from evals.artifacts import require_artifact_path  # noqa: E402
from evals.smoke.report_placeholder_regression import (  # noqa: E402
    DAILY_RUNS,
    WEEKLY_RUNS,
    periods,
)

STATE_FILE = require_artifact_path(REPO_ROOT / "eval-artifacts" / "period-fixtures-state.json")
MAX_ATTEMPTS = 8
#: Minimum seconds between API calls. The trial stack allows 120 requests per
#: minute per IP, and a rate-limit trip surfaces as HTTP 500 (the middleware
#: raises inside BaseHTTPMiddleware, so starlette never applies the 429 handler),
#: therefore requests are paced below the cap and a 500 carrying the Chinese
#: rate-limit message is retried like a 429.
MIN_INTERVAL = 0.7
RATE_LIMIT_MARKER = "请求过于频繁"


def _is_rate_limited(status: int, data) -> bool:
    if status == 429:
        return True
    if status != 500:
        return False
    return RATE_LIMIT_MARKER in json.dumps(data or {}, ensure_ascii=False)
#: Period indexes the regression relies on for its zero-activity coverage.
EMPTY_DAILY_LABELS = {"year_start"}
EMPTY_WEEKLY_INDEXES = {WEEKLY_RUNS - 1}


def _sleep_for(headers, attempt: int) -> float:
    """Honour Retry-After, else back off exponentially (rate limiter is per IP)."""
    try:
        return max(1.0, float(headers.get("Retry-After") or 0))
    except (TypeError, ValueError):
        return min(30.0, 2.0 * (attempt + 1))


class Client:
    """Minimal HTTP client that waits out the API's 429s instead of failing."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token: str | None = None
        self.requests = 0
        self._last_request = 0.0

    def request(self, method: str, path: str, payload=None) -> tuple[int, Any]:
        self._pace()
        status, data = 0, {}
        for attempt in range(MAX_ATTEMPTS):
            status, data, headers = self._request_once(method, path, payload)
            if not _is_rate_limited(status, data):
                return status, data
            time.sleep(_sleep_for(headers, attempt))
        return status, data

    def _pace(self) -> None:
        wait = MIN_INTERVAL - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def _request_once(self, method: str, path: str, payload=None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers=headers,
            method=method,
        )
        self.requests += 1
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, json.load(response), response.headers
        except urllib.error.HTTPError as exc:
            try:
                body = json.load(exc)
            except ValueError:
                body = {}
            return exc.code, body, exc.headers

    def login(self, username: str, password: str) -> None:
        status, data = self.request(
            "POST", "/api/v1/auth/login", {"username": username, "password": password}
        )
        if status != 200:
            raise SystemExit(f"login failed: HTTP {status}")
        self.token = data["access_token"]


def plan_rows(
    project_id: str, reporter: date, owner_id: str | None, time_log_target: str,
    existing: list[dict] | None = None,
) -> list[dict]:
    """One row per fixture write, keyed so a re-run skips what already exists."""
    existing = existing or []
    rows: list[dict] = []
    for index in range(DAILY_RUNS):
        start, _end, label = periods(reporter, "daily", index)
        if label in EMPTY_DAILY_LABELS:
            continue
        rows.append({
            "kind": f"daily:{label}", "day": start,
            "payload": {
                "title": f"{FIXTURE_PREFIX}日报事项", "type": "story",
                "status": "in_progress", "priority": "medium", "owner_id": owner_id,
                "start_date": start, "due_date": start,
                "original_estimate": 4, "remaining_estimate": 2, "story_points": 4,
            },
        })
    for index in range(WEEKLY_RUNS):
        start, end, label = periods(reporter, "weekly", index)
        if index in EMPTY_WEEKLY_INDEXES:
            continue
        # The label carries the rotation number; titles must stay digit-free.
        base = WEEK_NUMBER.sub("", label.split(":")[0])
        for day, suffix in ((start, "start"), (end, "end")):
            rows.append({
                "kind": f"weekly:{label}:{suffix}", "day": day,
                "payload": {
                    "title": f"{FIXTURE_PREFIX}周报事项 {base} {suffix}", "type": "bug",
                    "status": "in_progress", "priority": "high", "owner_id": owner_id,
                    "start_date": day, "due_date": day,
                    "original_estimate": 6, "remaining_estimate": 3, "story_points": 6,
                },
            })
    rows.append({
        "kind": "unplanned", "day": None,
        "payload": {
            "title": f"{FIXTURE_PREFIX}未排期事项", "type": "task", "status": "needs_triage",
            "priority": "low", "owner_id": owner_id,
        },
    })
    for offset in range(21):
        day = reporter - timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        rows.append({
            "kind": "time_log", "day": day.isoformat(),
            "payload": {
                "work_item_id": time_log_target,
                "hours": 2.0 + (offset % 4) * 0.5,
                "logged_date": day.isoformat(),
                "description": "回归工时",
            },
        })
    for row in rows:
        row["project"] = project_id
    # The rollup follows the deadline, so the window-total placeholders
    # (work_hours.actual_hours, story points, original estimates) are only
    # non-zero if a single item carries the whole period's total. Each of the
    # daily periods therefore gets one designated carry-all item.
    for row in rows:
        if row["kind"] != "daily:today":
            continue
        row["payload"].update({
            "original_estimate": 80, "remaining_estimate": 40, "story_points": 80,
            "due_date": CARRY_ALL_DAY.isoformat(),
        })
        row["carry_all"] = True
    # Time logs are logged against a dated item and roll up to the window they
    # fall in, so the hours are real per period without exceeding the cap.
    if existing:
        target = next(
            (row for row in existing if DATE_ONLY.fullmatch(str(row.get("due_date") or ""))),
            None,
        )
        if target is not None:
            for row in rows:
                if row["kind"] == "time_log":
                    row["payload"]["work_item_id"] = target["id"]
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--username", default="trial-admin")
    parser.add_argument("--password", default=os.environ.get("TRIAL_PASSWORD"))
    parser.add_argument("--project", default=None, help="second project key (default: most items)")
    parser.add_argument("--min-items", type=int, default=50)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not args.password:
        creds = REPO_ROOT / "deploy" / "local-trial-credentials.txt"
        for line in creds.read_text().splitlines():
            if line.startswith("password="):
                args.password = line.split("=", 1)[1]

    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {"created": []}
    created: set[str] = set(state.get("created", []))

    client = Client(args.base_url)
    client.login(args.username, args.password)
    status, payload = client.request("GET", "/api/v1/projects")
    projects = payload if isinstance(payload, list) else (payload or {}).get("items") or []
    trial = next((p for p in projects if p.get("key") == "TRIAL"), None)
    if trial is None:
        raise SystemExit("TRIAL project not found")
    status, me = client.request("GET", "/api/v1/auth/me")
    owner_id = (me or {}).get("id")

    second = None
    if args.project:
        second = next((p for p in projects if p.get("key") == args.project), None)
    else:
        candidates: list[tuple[int, dict]] = []
        for project in projects:
            if project.get("key") == "TRIAL":
                continue
            code, rows = client.request(
                "GET", f"/api/v1/work-items?project_id={project['id']}&limit=200"
            )
            if code == 200:
                listed = rows if isinstance(rows, list) else (rows or {}).get("items") or []
                candidates.append((len(listed), project))
        candidates.sort(key=lambda row: -row[0])
        if not candidates or candidates[0][0] < args.min_items:
            raise SystemExit(
                f"no project with >= {args.min_items} items: {[c[0] for c in candidates[:5]]}"
            )
        second = candidates[0][1]
    if second is None:
        raise SystemExit(f"project {args.project!r} not found")

    reporter = date.today()
    targets = [trial, second]
    # Each project logs its time against its own first work item, so both have a
    # non-zero actual_hours series (the management report scopes work hours to the
    # period, and both projects must have something to report).
    inventory: dict[str, list[dict]] = {}
    log_targets: dict[str, str] = {}
    for project in targets:
        code, rows = client.request(
            "GET", f"/api/v1/work-items?project_id={project['id']}&limit=200"
        )
        listed = rows if isinstance(rows, list) else (rows or {}).get("items") or []
        inventory[project["id"]] = listed
        # The carry-all item is what every time log is logged against.
        carrier = next(
            (
                row for row in listed
                if str(row.get("due_date") or "") == CARRY_ALL_DAY.isoformat()
                and str(row.get("title") or "").startswith(FIXTURE_PREFIX)
            ),
            None,
        )
        if carrier is None and listed:
            log_targets[project["id"]] = listed[0]["id"]
        elif carrier is not None:
            log_targets[project["id"]] = carrier["id"]
    missing = [p.get("key") for p in targets if p["id"] not in log_targets]
    if missing:
        raise SystemExit(f"no work item to attach time logs to in {missing}")
    planned = [
        row
        for target in targets
        for row in plan_rows(
            target["id"], reporter, owner_id,
            log_targets[target["id"]], inventory[target["id"]],
        )
    ]
    pending = [
        row for row in planned
        if f"{row['project']}|{row['kind']}|{row['day']}" not in created
    ]
    print(f"reporter={reporter} owner={owner_id} projects={[p.get('key') for p in targets]}")
    print(f"planned={len(planned)} pending={len(pending)} (state file {STATE_FILE})")
    if not args.apply:
        by_kind: dict[str, int] = {}
        for row in planned:
            bucket = row["kind"].split(":")[0]
            by_kind[bucket] = by_kind.get(bucket, 0) + 1
        print("plan (dry run):", json.dumps(by_kind, ensure_ascii=False))
        return 0

    renamed = made_items = made_logs = failed = 0
    if args.apply:
        for project in targets:
            for item in inventory[project["id"]]:
                title = str(item.get("title") or "")
                if not title.startswith(("R9 ", FIXTURE_PREFIX)):
                    continue
                cleaned = clean_fixture_title(title)
                if cleaned is None or cleaned == title:
                    continue
                status, data = client.request(
                    "PUT", f"/api/v1/work-items/{item['id']}", {"title": cleaned},
                )
                if status < 400:
                    renamed += 1
                else:
                    failed += 1
                    print(f"retitle failed {status}: {str(data)[:160]}")
                    if not data:
                        raise SystemExit("retitle failed with an empty body; re-run later")
    for row in pending:
        marker = f"{row['project']}|{row['kind']}|{row['day']}"
        payload = {**row["payload"]}
        if row["kind"] == "time_log":
            payload = dict(payload)
            status, data = client.request("POST", "/api/v1/time-logs", payload)
        else:
            payload = {"project_id": row["project"], **payload}
            if not payload.get("owner_id"):
                payload.pop("owner_id", None)
            status, data = client.request("POST", "/api/v1/work-items", payload)
        if status < 400:
            created.add(marker)
            if row["kind"] == "time_log":
                made_logs += 1
            else:
                made_items += 1
        else:
            failed += 1
            print(f"{row['kind']} failed {status}: {str(data)[:200]}")
    STATE_FILE.write_text(json.dumps({"created": sorted(created)}, ensure_ascii=False, indent=1))
    print(f"renamed={renamed} created items={made_items} time_logs={made_logs} failed={failed} "
          f"requests={client.requests}; state={STATE_FILE}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
