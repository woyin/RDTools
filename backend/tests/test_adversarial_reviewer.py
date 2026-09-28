"""Adversarial Reviewer Agent tests (A11, R27)."""

import json

import pytest

from app.ai.agents.adversarial_reviewer import (
    AdversarialReport,
    run_adversarial_review,
    static_adversarial_scan,
)

DIFF_WITH_SECRET = """\
diff --git a/app/config.py b/app/config.py
+++ b/app/config.py
@@ -1,3 +1,4 @@
 import os
+API_KEY = "sk-live-1234567890abcdef"
 def load():
     return os.environ.get("API_KEY")
"""

DIFF_WITH_SQL_INJECTION = """\
diff --git a/app/db.py b/app/db.py
+++ b/app/db.py
@@ -1,2 +1,3 @@
 async def find(name):
+    result = await db.execute(f"SELECT * FROM users WHERE name = '{name}'")
     return result
"""

DIFF_CLEAN = """\
diff --git a/app/x.py b/app/x.py
+++ b/app/x.py
@@ -1,2 +1,3 @@
+def add(a: int, b: int) -> int:
+    return a + b
"""


def test_static_scan_detects_hardcoded_secret_as_blocking():
    report_findings = static_adversarial_scan(DIFF_WITH_SECRET)
    assert any(f.severity == "error" and "硬编码" in f.description for f in report_findings)
    assert all(f.source == "static" for f in report_findings)
    assert all(f.file == "app/config.py" for f in report_findings)


def test_static_scan_detects_sql_concatenation():
    findings = static_adversarial_scan(DIFF_WITH_SQL_INJECTION)
    assert any("SQL" in f.description or "注入" in f.description for f in findings)
    assert any(f.severity == "error" for f in findings)


def test_clean_diff_produces_no_findings():
    assert static_adversarial_scan(DIFF_CLEAN) == []
    assert static_adversarial_scan("") == []


def test_scan_ignores_removed_lines():
    diff = """\
diff --git a/app/old.py b/app/old.py
--- a/app/old.py
+++ b/app/old.py
@@ -1,2 +1,1 @@
-API_KEY = "sk-live-1234567890abcdef"
 def main():
"""
    assert static_adversarial_scan(diff) == []


def test_report_block_flag_and_blocking_findings():
    findings = static_adversarial_scan(DIFF_WITH_SECRET)
    report = AdversarialReport(findings=findings)
    assert report.blocking is False  # must be computed via run_adversarial_review
    report2 = AdversarialReport(findings=findings, blocking=True)
    assert report2.blocking_findings
    assert report2.to_dict()["blocking"] is True
    assert report2.to_dict()["findings"][0]["severity"] == "error"


@pytest.mark.asyncio
async def test_run_review_static_only_blocks_on_secret():
    report = await run_adversarial_review(DIFF_WITH_SECRET, provider=None)
    assert isinstance(report, AdversarialReport)
    assert report.blocking is True
    assert report.mode == "static"


@pytest.mark.asyncio
async def test_run_review_clean_diff_passes_gate():
    report = await run_adversarial_review(DIFF_CLEAN, provider=None)
    assert report.blocking is False
    assert report.findings == []


@pytest.mark.asyncio
async def test_run_review_combines_llm_findings():
    class LLMProvider:
        async def chat_completion(self, messages, **kwargs):
            return json.dumps(
                {
                    "findings": [
                        {
                            "severity": "error",
                            "file": "app/x.py",
                            "line": 3,
                            "description": "未捕获异常会导致请求 500",
                            "action": "ask-user",
                        }
                    ]
                }
            )

    report = await run_adversarial_review(DIFF_CLEAN, provider=LLMProvider())
    assert report.mode == "static+llm"
    assert report.blocking is True
    assert any("未捕获异常" in f.description for f in report.findings)


@pytest.mark.asyncio
async def test_llm_failure_degrades_to_static():
    class BrokenProvider:
        async def chat_completion(self, messages, **kwargs):
            raise RuntimeError("down")

    report = await run_adversarial_review(DIFF_CLEAN, provider=BrokenProvider())
    assert report.mode == "static"
    assert report.blocking is False
