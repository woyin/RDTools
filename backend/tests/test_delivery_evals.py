"""Tests for T23: versioned delivery evaluation cases."""

import json
from pathlib import Path


def test_eval_dataset_schema_and_integrity():
    """T23: Load versioned evaluation dataset and assert schema and forbidden constraints."""
    dataset_path = Path(__file__).parent.parent / "evals" / "datasets" / "delivery_benchmarks.json"
    assert dataset_path.exists()

    with open(dataset_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert data["version"] == "1.0"
    assert "cases" in data
    assert len(data["cases"]) >= 3

    for case in data["cases"]:
        assert "id" in case
        assert "category" in case
        assert "provenance" in case
        assert case["provenance"] in ("synthetic", "sanitized_real")
        assert "expected" in case
        assert "forbidden" in case
