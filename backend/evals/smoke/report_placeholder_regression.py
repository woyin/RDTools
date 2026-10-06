"""JR-AI08 R8-R01 regression: real report generation against the trial stack.

Runs the *deployed* 18080 trial backend (HTTP only — the deployed image is what
the acceptor will test) and really generates reports through the public API:

* two projects: ``TRIAL`` and a project with at least 50 visible items;
* per project: 20 daily + 20 weekly reports (80 total) over a frozen matrix of
  periods that covers cross-month weeks, a cross-year week, plain in-month days,
  days with zero activity and weeks with zero activity;
* for every run: the task must reach ``succeeded``, and every number the
  narrative renders must equal the value of the same field in
  ``GET /reports/projects/{id}/management`` for that exact period.

Raw evidence (one JSON per run plus a summary) goes to ``eval-artifacts/``; it is
registered in ``docs/verification/raw-evidence-manifest.json`` by the operator.

Usage (repository root):
    backend/.venv/bin/python backend/evals/smoke/report_placeholder_regression.py \
        --base-url http://127.0.0.1:18080 [--runs-per-kind 20] [--projects TRIAL,+biggest]

``--runs-per-kind`` sets the daily and weekly count per project (default: the
acceptance matrix of 20+20). The period matrix adapts: the first, second and
year-boundary periods are always included, the last index of each kind is kept
free of activity, and older periods are filled in between.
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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from evals.artifacts import require_artifact_path, timestamped_prefix  # noqa: E402

PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
DIGITS = re.compile(r"[0-9０-９]")
#: Every placeholder family must come from the management report, because the
#: acceptance criterion is that each rendered number maps to a management value.
#: Period bounds are the requested window, which the management call echoes back.
REQUIRED_FAMILIES = ("metrics.", "period.")
#: Digits and Chinese numerals inside a title are exactly what the model copies,
#: so the fixture projects' titles are kept free of them (see FIXTURE_TITLE).
TITLE_NUMBER_WORDS = re.compile(r"[一二两三三十零百千万]")
#: Only the regression's own R9 fixtures are held to that rule; older trial items
#: have historical titles and are not part of the measurement.
FIXTURE_TITLE = re.compile(r"^(?:回归|R9 )")
#: The regression always runs 20 daily + 20 weekly per project, so the frozen
#: period matrix is shared with the fixture seeder (report_period_fixtures.py).
DAILY_RUNS = 20
WEEKLY_RUNS = 20


def _flatten(prefix: str, value: Any, out: dict[str, Any]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"project_id", "date_from", "date_to", "as_of", "warnings"}:
                continue
            _flatten(f"{prefix}.{key}", item, out)
    elif isinstance(value, (bool, int, float, str)):
        out[prefix] = value


def _format(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:g}"
    if value is None:
        return ""
    return str(value)


def _resolve(document: dict[str, Any], dotted: str) -> Any:
    current: Any = document
    for part in dotted.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _canonical(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):g}"
    return str(value).strip()


def _narrative_texts(narrative: dict[str, Any]) -> list[str]:
    texts = [str(narrative.get("summary") or "")]
    for section in ("highlights", "risks", "next_steps"):
        for entry in narrative.get(section) or []:
            texts.append(str(entry.get("text") or ""))
    return texts


def _rendered_texts(rendered: dict[str, Any]) -> list[str]:
    return _narrative_texts(rendered)


MAX_ATTEMPTS = 10
#: Pacing: the AI endpoints allow 30 requests/minute per user, and a rate-limit
#: trip currently surfaces as HTTP 500 (see report_period_fixtures.py), so calls
#: are paced and a rate-limited response is retried.
MIN_INTERVAL = 1.2


def _is_rate_limited(status: int, data) -> bool:
    if status == 429 or status == 408:
        return True
    if status != 500:
        return False
    return "请求过于频繁" in json.dumps(data or {}, ensure_ascii=False)


def _sleep_for(headers, attempt: int) -> float:
    """Honour Retry-After, else back off exponentially (the limiter is per-IP)."""
    try:
        return max(1.0, float(headers.get("Retry-After") or 0))
    except (TypeError, ValueError):
        return min(30.0, 2.0 * (attempt + 1))


class Client:
    def __init__(self, base_url: str, token: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._last_request = 0.0

    def request(
        self, method: str, path: str, payload: dict | None = None, timeout: float = 240.0,
    ) -> tuple[int, Any]:
        self._pace()
        status, data = 0, {}
        for attempt in range(MAX_ATTEMPTS):
            status, data, headers = self._request_once(method, path, payload, timeout)
            if not _is_rate_limited(status, data):
                return status, data
            time.sleep(_sleep_for(headers, attempt))
        return status, data

    def _pace(self) -> None:
        wait = MIN_INTERVAL - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def _request_once(self, method: str, path: str, payload: dict | None, timeout: float):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, json.load(response), response.headers
        except urllib.error.HTTPError as exc:
            try:
                body = json.load(exc)
            except ValueError:
                body = {}
            return exc.code, body, exc.headers

    def login(self, username: str, password: str) -> None:
        status, data = self.request("POST", "/api/v1/auth/login", {"username": username, "password": password})
        if status != 200 or "access_token" not in data:
            raise SystemExit(f"login failed: HTTP {status} {data}")
        self.token = data["access_token"]


def _week(start: date, label: str) -> tuple[str, str, str]:
    end = start + timedelta(days=6)
    if start.year != end.year:
        bucket = "cross_year"
    elif start.month != end.month:
        bucket = "cross_month"
    else:
        bucket = "in_month"
    return start.isoformat(), end.isoformat(), f"{label}:{bucket}"


def periods(reporter: date, kind: str, index: int) -> tuple[str, str, str]:
    """Frozen, deterministic period matrix (same on both projects).

    daily: today, yesterday, the year boundary, the year-start day (kept empty), then
    progressively older days (the oldest one is kept empty).
    weekly: this week, last week, the week straddling New Year, the two weeks
    around the previous month boundary, then progressively older weeks (the oldest
    one is kept empty).
    """
    if kind == "daily":
        if index == 0:
            window, label = reporter, "today"
        elif index == 1:
            window, label = reporter - timedelta(days=1), "yesterday"
        elif index == 2:
            window, label = date(reporter.year - 1, 12, 31), "year_end"
        elif index == 3:
            window, label = date(reporter.year, 1, 1), "year_start"
        elif index >= DAILY_RUNS - 1:
            window, label = date(reporter.year - 1, 3, 4), "oldest_empty_day"
        else:
            window = reporter - timedelta(days=2 + (index - 4) * 3)
            label = "older_day"
        return window.isoformat(), window.isoformat(), label
    monday = reporter - timedelta(days=reporter.weekday())
    if index == 0:
        return _week(monday, "current_week")
    if index == 1:
        return _week(monday - timedelta(days=7), "last_week")
    if index == 2:
        # The ISO week that contains 31 Dec / 1 Jan.
        boundary = date(reporter.year - 1, 12, 29)
        return _week(boundary - timedelta(days=boundary.weekday()), "year_boundary_week")
    if index == 3:
        # The week containing the last day of last month (always month-straddling).
        first_of_month = reporter.replace(day=1)
        last_of_prev = first_of_month - timedelta(days=1)
        return _week(last_of_prev - timedelta(days=last_of_prev.weekday()), "month_end_week")
    if index == 4:
        # The week containing the first day of last month (always month-straddling).
        first_of_month = reporter.replace(day=1)
        first_of_prev = (first_of_month - timedelta(days=1)).replace(day=1)
        return _week(first_of_prev - timedelta(days=first_of_prev.weekday()), "month_start_week")
    if index >= WEEKLY_RUNS - 1:
        # Kept free of any in-window item by the fixture seeder.
        return _week(date(reporter.year - 2, 1, 6), "oldest_empty_week")
    weeks_back = [2, 3, 4, 8, 12, 16, 20, 24, 36, 48, 60, 70][(index - 5) % 12]
    return _week(monday - timedelta(days=weeks_back * 7), f"older_week_{weeks_back}")


def wait_for_task(client: Client, task_id: str, project_id: str, deadline_seconds: float = 200.0):
    deadline = time.monotonic() + deadline_seconds
    body: dict[str, Any] = {}
    while time.monotonic() < deadline:
        status, body = client.request(
            "GET",
            f"/api/v1/ai/project-reports/drafts/tasks/{task_id}?project_id={project_id}",
        )
        if status != 200:
            return body, False
        if body.get("status") in {"succeeded", "failed", "cancelled"}:
            return body, True
        time.sleep(3.0)
    return {**body, "status": body.get("status") or "timeout"}, False


def verify_narrative(run: dict[str, Any], management: dict[str, Any]) -> list[str]:
    """Return the list of invariant violations (empty means the run is good).

    Invariants: the task succeeded; no digit appears outside a placeholder; every
    placeholder resolves to a field of the management report and carries a source
    metric; and the rendered text has nothing left to expand. A narrative that
    cites no number at all is acceptable (there is nothing to verify) and is
    reported separately as ``placeholder_coverage`` evidence.
    """
    problems: list[str] = []
    narrative = run.get("narrative") or {}
    rendered = narrative.get("rendered") or {}
    provenance = narrative.get("placeholders") or {}
    texts = _narrative_texts(narrative)
    keys = sorted({key.strip() for text in texts for key in PLACEHOLDER.findall(text)})

    if not texts or not texts[0].strip():
        problems.append("narrative has no summary text")
    for key in keys:
        if not key.startswith(REQUIRED_FAMILIES):
            problems.append(f"unknown placeholder family: {key}")
    leaked = [text for text in texts if DIGITS.search(PLACEHOLDER.sub(" ", text))]
    if leaked:
        problems.append(f"bare digit outside a placeholder: {leaked[0][:80]}")
    if any(PLACEHOLDER.search(text) for text in _rendered_texts(rendered)):
        problems.append("rendered text still contains a placeholder")
    if not str(rendered.get("summary") or "").strip():
        problems.append("rendered summary is missing")

    values = dict(run.get("placeholder_values") or {})
    for key in keys:
        if key not in provenance:
            problems.append(f"placeholder missing from provenance: {key}")
            continue
        row = provenance[key] or {}
        expected = values.get(key)
        if expected is None:
            problems.append(f"placeholder not resolvable from management report: {key}")
            continue
        if row.get("value") != _format(expected):
            problems.append(
                f"provenance value mismatch for {key}: {row.get('value')!r} != {_format(expected)!r}"
            )
        if not row.get("source"):
            problems.append(f"placeholder without source metric: {key}")
        # The rendered number must be the management-report number.
        if _format(expected) and _format(expected) not in " ".join(_rendered_texts(rendered)):
            problems.append(f"rendered text does not contain the management value for {key}")

    run["placeholder_keys"] = keys
    return problems


def collect_project_all(client: Client, projects: list[dict[str, Any]], output: dict[str, Any], started: float) -> None:
    """Run the full daily+weekly matrix on every project.

    Acceptance asks for 20 daily and 20 weekly reports on each of two projects —
    eighty real generations — so each project gets its own complete slate rather
    than a shared one. Projects are interleaved (one run each, alternating) so the
    per-user rate limit sees a low sustained cadence.
    """
    reporter = date.today()
    totals = {project["id"]: _empty_summary(project) for project in projects}
    slates: dict[str, list[tuple[str, int, dict[str, Any]]]] = {}
    for project in projects:
        slate: list[tuple[str, int, dict[str, Any]]] = []
        for kind, count in (("daily", DAILY_RUNS), ("weekly", WEEKLY_RUNS)):
            for index in range(count):
                date_from, date_to, label = periods(reporter, kind, index)
                slate.append((kind, index, {
                    "report_type": kind, "date_from": date_from, "date_to": date_to,
                    "period_label": label, "index": index,
                }))
        slates[project["id"]] = slate
    # One run from each project per round, until every project has exhausted its
        # own slate — that is how each project reaches 20 daily + 20 weekly.
    cursors = {project["id"]: 0 for project in projects}
    for round_index in range(max(len(slate) for slate in slates.values())):
        for project in projects:
            slate = slates[project["id"]]
            cursor = cursors[project["id"]]
            if cursor >= len(slate):
                continue
            cursors[project["id"]] = cursor + 1
            kind, index, spec = slate[cursor]
            summary = totals[project["id"]]
            run = run_one(client, project, spec, output, started)
            run["index"] = index
            output["runs"].append(run)
            summary["runs"] += 1
            summary["period_labels"][spec["period_label"]] = run.get("ok")
            summary["attempt_counts"][str(run.get("attempt_count"))] = (
                summary["attempt_counts"].get(str(run.get("attempt_count")), 0) + 1
            )
            if run.get("seconds") is not None:
                summary["durations"].append(run["seconds"])
            if run.get("placeholder_keys"):
                summary["runs_with_placeholders"] += 1
            else:
                summary["runs_without_placeholders"] += 1
            if run.get("empty_period"):
                summary["empty_periods"] += 1
            if run.get("ok"):
                summary["succeeded"] += 1
            else:
                summary["failed"] += 1
                summary["problems"].append(run)
            print(
                f"   [{summary['runs']}/{len(slate)}] {project.get('key')} {kind} "
                f"{spec['date_from']}~{spec['date_to']} {spec['period_label']} "
                f"ok={run.get('ok')} attempts={run.get('attempt_count')} "
                f"{run.get('seconds')}s {run.get('problems') or ''}",
                flush=True,
            )
    for project in projects:
        summary = totals[project["id"]]
        summary["elapsed_seconds"] = round(time.monotonic() - started, 1)
        output["projects"].append(summary)


def _empty_summary(project: dict[str, Any]) -> dict[str, Any]:
    return {
        "project_id": project["id"],
        "project_key": project.get("key"),
        "item_count": 0,
        "runs": 0,
        "succeeded": 0,
        "failed": 0,
        "period_labels": {},
        "problems": [],
        "attempt_counts": {},
        "durations": [],
        "runs_with_placeholders": 0,
        "runs_without_placeholders": 0,
        "empty_periods": 0,
    }


def run_one(
    client: Client, project: dict[str, Any], spec: dict[str, Any],
    output: dict[str, Any], started: float,
) -> dict[str, Any]:
    """Execute one report task end-to-end and verify its narrative."""
    project_id = project["id"]
    kind = spec["report_type"]
    date_from, date_to = spec["date_from"], spec["date_to"]
    label = spec["period_label"]
    run: dict[str, Any] = {
        "project_key": project.get("key"),
        "report_type": kind,
        "date_from": date_from,
        "date_to": date_to,
        "period_label": label,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    # Titles carrying digits are the one thing the prompt cannot be saved from, so
    # the fixture projects must not contain them. Guard the measurement.
    code, rows = client.request(
        "GET", f"/api/v1/work-items?project_id={project_id}&limit=200"
    )
    listed = rows if isinstance(rows, list) else (rows or {}).get("items") or []
    run["item_count"] = len(listed)
    offenders = [
        row.get("key") or row.get("title")
        for row in listed
        if (DIGITS.search(str(row.get("title") or "")) or TITLE_NUMBER_WORDS.search(str(row.get("title") or "")))
        and FIXTURE_TITLE.search(str(row.get("title") or ""))
    ]
    if offenders:
        run["ok"] = False
        run["problems"] = [
            "fixture titles contain verifiable numbers, which no prompt can prevent "
            f"the model from copying: {offenders[:5]}"
        ]
        return run
    begin = time.monotonic()
    status, data = client.request("POST", "/api/v1/ai/project-reports/drafts", {
        "project_id": project_id,
        "report_type": kind,
        "date_from": date_from,
        "date_to": date_to,
    })
    run["enqueue_status"] = status
    task_id = (data or {}).get("task_id") if isinstance(data, dict) else None
    if status != 202 or not task_id:
        run["ok"] = False
        run["problems"] = [f"enqueue HTTP {status}: {str(data)[:200]}"]
        return run
    body, terminal = wait_for_task(client, task_id, project_id)
    run["task_status"] = body.get("status")
    run["attempt_count"] = body.get("attempt_count")
    run["attempts"] = body.get("attempts")
    run["error_code"] = body.get("error_code")
    run["error_detail"] = body.get("error_detail")
    run["seconds"] = round(time.monotonic() - begin, 2)

    problems: list[str] = []
    if not terminal:
        problems.append("task did not reach a terminal state")
    elif body.get("status") != "succeeded":
        problems.append(
            f"task {body.get('status')}: {body.get('error_code')} {body.get('error_detail')}"
        )
    if not problems:
        draft_id = body.get("draft_id")
        status, drafts = client.request(
            "GET", f"/api/v1/ai/project-reports/drafts?project_id={project_id}"
        )
        match = [d for d in (drafts or []) if isinstance(d, dict) and d.get("id") == draft_id]
        if not match:
            problems.append("draft not listed after success")
        else:
            payload = match[0].get("payload") or {}
            run["narrative"] = payload.get("narrative")
            run["draft_metrics"] = payload.get("metrics") or {}
            run["metrics_hash"] = abs(
                hash(json.dumps(payload.get("metrics") or {}, sort_keys=True))
            ) % (10 ** 12)
        status, management = client.request(
            "GET",
            "/api/v1/reports/projects/" + project_id + "/management"
            + f"?date_from={date_from}&date_to={date_to}",
        )
        if status != 200:
            problems.append(f"management report HTTP {status}")
        else:
            run["management_status"] = status
            # The management report is the authority for every metrics.* value.
            draft_metrics = run.get("draft_metrics") or {}
            # The report's as_of is the management report's basis date and is not a
            # management field; the draft records it, so seed it from there.
            values = {
                "period.start": date_from,
                "period.end": date_to,
                "period.as_of": str(draft_metrics.get("as_of") or date_to),
                "period.report_type": str(run.get("report_type") or ""),
            }
            _flatten("metrics", management, values)
            run["placeholder_values"] = values
            hours = _resolve(management, "work_hours.actual_hours") or 0
            # "No activity at all" is a classification of the period, not a value
            # the narrative may cite: the item requires periods with nothing
            # happening, so count how many measured periods were like that. The
            # activity log is used only for the classification (and is outside the
            # placeholder contract, which is limited to management-sourced values).
            status, act = client.request(
                "GET", f"/api/v1/activities/?project_id={project_id}&limit=100&offset=0"
            )
            events: list[dict[str, Any]] = []
            if status == 200:
                events = [
                    row for row in (act or [])
                    if date_from <= str(row.get("created_at") or "")[:10] <= date_to
                ]
                run["activity_reported_by_api"] = len(events)
            run["empty_period"] = float(hours) == 0 and len(events) == 0
            problems.extend(verify_narrative(run, management))
    run["ok"] = not problems
    run["problems"] = problems
    return run


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--username", default=os.environ.get("TRIAL_USERNAME", "trial-admin"))
    parser.add_argument("--password", default=os.environ.get("TRIAL_PASSWORD"))
    parser.add_argument("--min-items", type=int, default=50)
    parser.add_argument(
        "--runs-per-kind", type=int, default=None,
        help="daily and weekly reports per project (default: the 20+20 matrix)",
    )
    parser.add_argument(
        "--projects", default="TRIAL,+biggest",
        help="comma-separated project keys; the token +biggest appends the "
             "largest other project (used for the >=50-item coverage)",
    )
    parser.add_argument("--label", default="r9-placeholder-regression")
    args = parser.parse_args()

    if args.runs_per_kind:
        # The period matrix and the fixture seeder read these module constants,
        # so shrinking the matrix for a quick pass must happen before collection.
        global DAILY_RUNS, WEEKLY_RUNS
        DAILY_RUNS = WEEKLY_RUNS = args.runs_per_kind

    if not args.password:
        creds = REPO_ROOT / "deploy" / "local-trial-credentials.txt"
        for line in creds.read_text().splitlines():
            if line.startswith("password="):
                args.password = line.split("=", 1)[1]
    if not args.password:
        raise SystemExit("no trial password available")

    started = time.monotonic()
    client = Client(args.base_url)
    client.login(args.username, args.password)
    status, version = client.request("GET", "/health/version")
    status, projects = client.request("GET", "/api/v1/projects")
    if isinstance(projects, dict):
        projects = projects.get("items") or projects.get("data") or []
    by_key = {project.get("key"): project for project in projects}
    wanted = [token for token in args.projects.split(",") if token]
    tally: dict[str, int] = {}
    selected: list[dict[str, Any]] = []
    for token in wanted:
        if token == "+biggest":
            candidates: list[tuple[int, dict[str, Any]]] = []
            for project in projects:
                if project.get("key") in by_key and project in selected:
                    continue
                code, items = client.request(
                    "GET", f"/api/v1/work-items?project_id={project['id']}&limit=200"
                )
                if code != 200:
                    continue
                if isinstance(items, dict):
                    items = items.get("items") or items.get("data") or []
                candidates.append((len(items), project))
            candidates.sort(key=lambda row: -row[0])
            if not candidates or candidates[0][0] < args.min_items:
                raise SystemExit(
                    f"no project with >= {args.min_items} items: {[c[0] for c in candidates[:5]]}"
                )
            count, project = candidates[0]
        else:
            project = by_key.get(token)
            if project is None:
                raise SystemExit(f"project not found: {token}")
            code, items = client.request(
                "GET", f"/api/v1/work-items?project_id={project['id']}&limit=200"
            )
            if isinstance(items, dict):
                items = items.get("items") or items.get("data") or []
            count = len(items) if code == 200 else 0
        selected.append(project)
        tally[project["id"]] = count
    if not selected:
        raise SystemExit("no projects selected")
    print(f"== projects {[p.get('key') for p in selected]} ==", flush=True)

    output: dict[str, Any] = {
        "label": args.label,
        "base_url": args.base_url,
        "deployed_commit": (version or {}).get("commit"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runs": [],
        "projects": [],
    }
    collect_project_all(client, selected, output, started)
    for summary in output["projects"]:
        summary["item_count"] = tally.get(summary["project_id"])
        print(
            f"   {summary['project_key']}: runs={summary['runs']} ok={summary['succeeded']} "
            f"failed={summary['failed']} empty_periods={summary['empty_periods']} "
            f"attempts={summary['attempt_counts']}",
            flush=True,
        )
        for problem in summary["problems"][:5]:
            print("   PROBLEM " + json.dumps({
                "report_type": problem.get("report_type"),
                "date_from": problem.get("date_from"),
                "date_to": problem.get("date_to"),
                "problems": problem.get("problems"),
            }, ensure_ascii=False)[:400], flush=True)

    total_runs = sum(p["runs"] for p in output["projects"])
    total_ok = sum(p["succeeded"] for p in output["projects"])
    labels = {
        key.split(":")[-1]
        for project in output["projects"]
        for key in project["period_labels"]
    }
    coverage = {
        "cross_month": any("cross_month" in key for project in output["projects"] for key in project["period_labels"]),
        "cross_year": any("cross_year" in key for project in output["projects"] for key in project["period_labels"]),
        "empty_period": any(project.get("empty_periods") for project in output["projects"]),
        "today": any("today" in key for project in output["projects"] for key in project["period_labels"]),
        "labels": sorted(labels),
    }
    output["coverage"] = coverage
    output["total_runs"] = total_runs
    output["total_succeeded"] = total_ok
    # Count only the projects actually measured: ``projects`` still holds the full
    # listing from the API at this point.
    output["expected_runs"] = (DAILY_RUNS + WEEKLY_RUNS) * len(output["projects"])
    # A period only counts as required coverage when the matrix is large enough to
    # contain it: at small --runs-per-kind the cross-month/cross-year/empty periods
    # are simply not part of the slate, and demanding them would fail every probe.
    required = []
    if WEEKLY_RUNS >= 4:
        required.append("cross_month")
    if WEEKLY_RUNS >= 3:
        required.append("cross_year")
    if DAILY_RUNS >= 4 or WEEKLY_RUNS >= 20:
        required.append("empty_period")
    output["required_coverage"] = required
    output["all_passed"] = (
        total_runs == total_ok == output["expected_runs"]
        and all(coverage[key] for key in required)
    )
    output["elapsed_seconds"] = round(time.monotonic() - started, 1)
    path = require_artifact_path(timestamped_prefix(args.label).with_suffix(".json"))
    path.write_text(json.dumps(output, ensure_ascii=False, indent=1))
    print(f"\ntotal {total_ok}/{total_runs} succeeded; evidence: {path}")
    return 0 if output["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
