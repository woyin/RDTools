"""Offline integration contract for the versioned retrieval benchmark."""

import pytest

from evals.retrieval.runner import load_dataset, run_benchmark


@pytest.mark.asyncio
async def test_retrieval_benchmark_measures_recall_citations_and_project_scope():
    dataset = load_dataset()

    report = await run_benchmark(dataset)

    assert report["dataset_provenance"] == "synthetic"
    assert report["corpus"] == {
        "source_count": 7,
        "project_count": 2,
        "query_count": 5,
        "categories": {
            "body_only": 1,
            "no_result": 1,
            "project_isolation": 1,
            "versioned_wiki_body": 1,
            "zh_synonym": 1,
        },
    }
    assert report["scope"]["external_model_calls"] == 0
    assert report["scope"]["source_version_returned_by_search_api"] is True

    for mode in ("keyword", "hybrid"):
        metrics = report["modes"][mode]
        assert metrics["mean_recall_at_k"] == 0.75
        assert metrics["recall_at_k_by_category"]["zh_synonym"] == 0.0
        assert metrics["citation_identity_accuracy"] == 1.0
        assert metrics["citation_version_coverage"] == 1.0
        assert metrics["permission_leak_count"] == 0
        assert metrics["no_result_accuracy"] == 1.0

    assert report["modes"]["keyword"]["mean_recall_at_k"] == (
        report["modes"]["hybrid"]["mean_recall_at_k"]
    )
