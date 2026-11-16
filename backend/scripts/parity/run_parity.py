#!/usr/bin/env python3
"""Replay an HTTP corpus against two servers and report behavioural diffs.

The Python implementation is the reference; the Go port is the candidate. Both
must run against the same schema and fixture rows. This harness is a CI-only
tool: the shipped service runs the Go binary alone.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# Values that legitimately differ between two servers on every run.
VOLATILE_KEYS = {"access_token", "pending_token"}
PLACEHOLDER = re.compile(r"\{([a-z_]+(?:\.[A-Za-z0-9_.\-]+)*)\}")


def _resolve_path(source: Any, dotted: str) -> Any:
    current = source
    for part in dotted.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            current = current[index] if index < len(current) else None
        else:
            return None
    return current


def _substitute(value: Any, context: dict[str, Any]) -> Any:
    """Replace {json.<path>} and {cases.<name>.<path>} with recorded values."""
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            token = match.group(1)
            if token == "name":
                return str(context.get("name", ""))
            head, _, rest = token.partition(".")
            if head == "json":
                resolved = _resolve_path(context.get("json"), rest)
            elif head == "cases":
                case_name, _, path = rest.partition(".")
                resolved = _resolve_path(context.get("cases", {}).get(case_name), path)
            else:
                resolved = None
            return "" if resolved is None else str(resolved)

        return PLACEHOLDER.sub(replace, value)
    if isinstance(value, list):
        return [_substitute(item, context) for item in value]
    if isinstance(value, dict):
        return {key: _substitute(item, context) for key, item in value.items()}
    return value


def _request(base_url: str, case: dict[str, Any], token: str | None) -> tuple[int, str, Any]:
    url = base_url.rstrip("/") + case["path"]
    body = None
    headers = {"Accept": "application/json"}
    if "json" in case:
        body = json.dumps(case["json"]).encode()
        headers["Content-Type"] = "application/json"
    elif "raw" in case:
        # Malformed bodies have to be sent verbatim to exercise the decoder.
        body = case["raw"].encode()
        headers["Content-Type"] = "application/json"
    headers.update(case.get("headers") or {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method=case.get("method", "GET"))
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return (
                response.status,
                response.headers.get("content-type", "").split(";")[0],
                _parse(response.read().decode("utf-8", "replace")),
            )
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            exc.headers.get("content-type", "").split(";")[0],
            _parse(exc.read().decode("utf-8", "replace")),
        )


def _parse(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _normalize(value: Any, drop: set[str]) -> Any:
    if isinstance(value, dict):
        return {
            key: ("<volatile>" if key in VOLATILE_KEYS else _normalize(item, drop))
            for key, item in value.items()
            if key not in drop
        }
    if isinstance(value, list):
        return [_normalize(item, drop) for item in value]
    return value


def _diff(expected: Any, actual: Any, path: str = "") -> list[str]:
    if isinstance(expected, bool) != isinstance(actual, bool):
        return [f"{path or '$'}: type mismatch ({expected!r} != {actual!r})"]
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return [] if expected == actual else [f"{path}: {expected!r} != {actual!r}"]
    if type(expected) is not type(actual):
        return [f"{path or '$'}: type {type(expected).__name__} != {type(actual).__name__}"]
    if isinstance(expected, dict):
        problems: list[str] = []
        for key in sorted(set(expected) | set(actual)):
            if key not in expected:
                problems.append(f"{path}.{key}: only in candidate")
            elif key not in actual:
                problems.append(f"{path}.{key}: missing in candidate")
            else:
                problems.extend(_diff(expected[key], actual[key], f"{path}.{key}"))
        return problems
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(expected)} != {len(actual)}"]
        problems = []
        for index, (left, right) in enumerate(zip(expected, actual)):
            problems.extend(_diff(left, right, f"{path}[{index}]"))
        return problems
    if expected != actual:
        return [f"{path}: {expected!r} != {actual!r}"]
    return []


def _compare(
    case: dict[str, Any],
    python: tuple[int, str, Any, list[Any]],
    go: tuple[int, str, Any, list[Any]],
) -> list[str]:
    drop = set(case.get("ignore") or [])
    problems: list[str] = []
    if python[0] != go[0]:
        problems.append(f"status: {python[0]} != {go[0]}")
    if python[1] != go[1]:
        problems.append(f"content-type: {python[1]!r} != {go[1]!r}")
    problems.extend(_diff(_normalize(python[2], drop), _normalize(go[2], drop)))
    if case.get("db_readback"):
        problems.extend(_diff(python[3], go[3], "readback"))
    return problems


def _statement_list(case: dict[str, Any], key: str, context: dict[str, Any]) -> list[str]:
    raw = case.get(key) or []
    if isinstance(raw, str):
        raw = [raw]
    return [_substitute(statement, context) for statement in raw]


def _serialize_row(row: Any) -> dict[str, Any]:
    serialized: dict[str, Any] = {}
    for name, value in dict(row).items():
        if value is None or isinstance(value, (str, int, float, bool)):
            serialized[name] = value
        else:
            serialized[name] = str(value)
    return serialized


async def _run_statements(database_url: str, statements: list[str]) -> list[Any]:
    import asyncpg

    connection = await asyncpg.connect(database_url)
    try:
        results: list[Any] = []
        for statement in statements:
            text = statement.strip()
            if not text:
                continue
            if text.lstrip().upper().startswith(("SELECT", "WITH")):
                rows = await connection.fetch(text)
                results.append([_serialize_row(row) for row in rows])
            else:
                await connection.execute(text)
        return results
    finally:
        await connection.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-url", required=True)
    parser.add_argument("--go-url", required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--database-url", help="Enables reset_sql and db_readback cases")
    args = parser.parse_args()

    cases = json.loads(Path(args.corpus).read_text())["cases"]
    tokens: dict[str, dict[str, str]] = {"python": {}, "go": {}}
    bodies: dict[str, dict[str, Any]] = {"python": {}, "go": {}}
    failures = 0
    for case in cases:
        results = {}
        for label, base_url in (("python", args.python_url), ("go", args.go_url)):
            source = case.get("token_from")
            token = tokens[label].get(source, None) if source else None
            prepared = {
                **case,
                "path": _substitute(case["path"], {
                    "name": case["name"], "cases": bodies[label], "json": bodies[label].get(case["name"]),
                }),
                "json": _substitute(case.get("json"), {
                    "name": case["name"], "cases": bodies[label],
                }) if "json" in case else case.get("json"),
            }
            prepared.pop("json", None) if prepared.get("json") is None else None
            needs_db = bool(case.get("reset_sql") or case.get("db_readback"))
            if needs_db and not args.database_url:
                raise SystemExit(f"case {case['name']} needs --database-url")
            readback: list[Any] = []
            if needs_db:
                context = {
                    "name": case["name"],
                    "cases": bodies[label],
                    "json": bodies[label].get(case["name"]),
                }
                asyncio.run(_run_statements(args.database_url, _statement_list(case, "reset_sql", context)))
            response = _request(base_url, prepared, token)
            bodies[label][case["name"]] = response[2]
            if case.get("db_readback"):
                context = {
                    "name": case["name"],
                    "cases": bodies[label],
                    "json": response[2],
                }
                readback = asyncio.run(_run_statements(args.database_url, _statement_list(case, "db_readback", context)))
            results[label] = (*response, readback)
        problems = _compare(case, results["python"], results["go"])
        capture = case.get("capture_token")
        if capture:
            for label in ("python", "go"):
                body = results[label][2]
                tokens[label][capture] = body.get("access_token", "") if isinstance(body, dict) else ""
        if problems:
            failures += 1
        print(f"{'OK' if not problems else 'DIFF':4s} {case['name']}")
        for problem in problems:
            print(f"      {problem}")
    print(f"\ncases: {len(cases)}, diffs: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
