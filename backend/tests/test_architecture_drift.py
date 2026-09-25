"""Architecture drift detection tests (K02, R32)."""

from pathlib import Path

import pytest

from app.knowledge.drift_detector import (
    DriftRule,
    build_adr_revision_proposal,
    parse_adr_directory,
    scan_change_manifest_for_drift,
    warnings_for_review_deck,
)


@pytest.fixture
def adr_dir(tmp_path: Path) -> Path:
    adr = tmp_path / "adr"
    adr.mkdir()
    (adr / "0001-sample.md").write_text(
        "# 决策示例\n\n实现中禁止使用 `sqlalchemy` 直接操作数据库；必须经过用例模块。\n",
        encoding="utf-8",
    )
    (adr / "0002-another.md").write_text(
        "# 其他决策\n\n系统不得引入 requests 作为 HTTP 客户端，统一使用 httpx。\n",
        encoding="utf-8",
    )
    return adr


def test_parse_adr_directory_extracts_forbidden_import_rules(adr_dir: Path):
    rules = parse_adr_directory(adr_dir)
    sources = {r.source_adr for r in rules}
    assert "0001-sample.md" in sources
    assert any(r.kind == "forbidden_import" and "sqlalchemy" in r.description for r in rules)


def test_parse_adr_directory_missing_dir_returns_empty(tmp_path: Path):
    assert parse_adr_directory(tmp_path / "nope") == []


def test_scan_detects_forbidden_import(adr_dir: Path):
    warnings = scan_change_manifest_for_drift(
        {"app/new.py": "import sqlalchemy\n\nasync def go(): pass\n"},
        adr_root=adr_dir,
    )
    assert any(w.rule.kind == "forbidden_import" for w in warnings)
    warning = warnings[0]
    assert warning.file == "app/new.py"
    assert warning.rule.excerpt_of(warning.excerpt)


def test_scan_flags_undeclared_governed_framework():
    warnings = scan_change_manifest_for_drift(
        {"app/queue.py": "import celery\n\n@app.task\ndef t(): ...\n"},
        adr_root=Path("/nonexistent"),
    )
    assert any(
        w.rule.kind == "framework_adoption" and "celery" in w.rule.description
        for w in warnings
    )


def test_clean_change_produces_no_warnings(adr_dir: Path):
    warnings = scan_change_manifest_for_drift(
        {"app/ok.py": "from app.work_items import status\n\ndef ok(): ...\n"},
        adr_root=adr_dir,
    )
    assert warnings == []


def test_revision_proposal_requires_human_review(adr_dir: Path):
    warnings = scan_change_manifest_for_drift(
        {"app/new.py": "import sqlalchemy\n"},
        adr_root=adr_dir,
    )
    proposal = build_adr_revision_proposal(warnings)
    assert proposal is not None
    assert proposal["requires_human_review"] is True
    assert proposal["proposal_type"] == "adr_revision"
    assert proposal["violations"]
    # No drift → no proposal.
    assert build_adr_revision_proposal([]) is None


def test_review_deck_format(adr_dir: Path):
    warnings = scan_change_manifest_for_drift(
        {"app/new.py": "import sqlalchemy\n"},
        adr_root=adr_dir,
    )
    deck_items = warnings_for_review_deck(warnings)
    assert deck_items
    item = deck_items[0]
    assert item["type"] == "ArchitectureDriftWarning"
    assert item["severity"] == "warning"
    assert item["adr"] == "0001-sample.md"


def test_manual_rule_matching():
    rule = DriftRule(
        source_adr="manual",
        kind="layer_boundary",
        pattern=__import__("re").compile(r"router\s+directly\s+imports\s+models"),
        description="路由不得直接导入模型",
    )
    assert rule.matches("x = 1  # router directly imports models here")
    assert not rule.matches("clean code")
