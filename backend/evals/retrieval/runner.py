"""Offline, repeatable recall benchmark for RDTools search.

Run from ``backend/`` with ``uv run python -m evals.retrieval.runner``.
The runner creates an isolated in-memory SQLite corpus and never reads the
application database or contacts an embedding/model provider.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import subprocess
import time
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401 - register the complete SQLAlchemy metadata
from app.core.database import Base
from evals.artifacts import require_artifact_path, timestamped_prefix
from app.models.comment import Comment
from app.models.project import Project
from app.models.user import User
from app.models.wiki import WikiPage, WikiPageVersion, WikiSpace
from app.models.work_item import WorkItem, WorkItemType, WorkItemStatus
from app.search import service as search_service

ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = ROOT.parent
DEFAULT_DATASET = ROOT / "evals" / "datasets" / "retrieval" / "retrieval_v1.json"
ENTITY_TYPES = {"work_item", "requirement", "wiki_page", "issue", "comment"}
SOURCE_TYPES = {"work_item", "requirement", "wiki_page", "comment"}
SEARCH_MODES = ("keyword", "hybrid")


def _stable_id(key: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"rdtools-retrieval-v1:{key}")


def _digest(value: Any) -> str:
    material = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def load_dataset(path: Path = DEFAULT_DATASET) -> dict[str, Any]:
    dataset = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(dataset, dict)
        or dataset.get("schema_version") != "1.0"
        or dataset.get("provenance") not in {"synthetic", "sanitized_real"}
    ):
        raise ValueError("检索数据集版本或来源无效")

    projects = dataset.get("projects")
    sources = dataset.get("sources")
    cases = dataset.get("cases")
    if not isinstance(projects, list) or not projects or not isinstance(sources, list) or not sources:
        raise ValueError("检索数据集必须包含项目和资料来源")
    if not isinstance(cases, list) or not cases:
        raise ValueError("检索数据集必须包含查询用例")

    project_keys = {p.get("key") for p in projects if isinstance(p, dict)}
    source_by_key = {s.get("key"): s for s in sources if isinstance(s, dict)}
    case_ids: set[str] = set()
    if len(project_keys) != len(projects) or None in project_keys:
        raise ValueError("项目 key 必须唯一且非空")
    if len(source_by_key) != len(sources) or None in source_by_key:
        raise ValueError("资料 key 必须唯一且非空")

    for source in sources:
        if (
            source.get("entity_type") not in SOURCE_TYPES
            or source.get("project_key") not in project_keys
            or not isinstance(source.get("source_version"), str)
            or not source["source_version"].strip()
        ):
            raise ValueError("资料类型、项目或版本标识无效")
        if source["entity_type"] == "comment":
            target = source_by_key.get(source.get("target_key"))
            if (
                target is None
                or target.get("entity_type") == "comment"
                or target.get("project_key") != source["project_key"]
            ):
                raise ValueError("评论必须关联到同项目中的非评论资料")

    for case in cases:
        if (
            not isinstance(case, dict)
            or not isinstance(case.get("id"), str)
            or case["id"] in case_ids
            or not isinstance(case.get("query"), str)
            or not case["query"].strip()
            or case.get("project_key") not in project_keys
            or type(case.get("k")) is not int
            or case["k"] < 1
        ):
            raise ValueError("查询用例 ID、查询文本、项目或 k 无效")
        case_ids.add(case["id"])
        entity_types = case.get("entity_types")
        if not isinstance(entity_types, list) or not entity_types or not set(entity_types) <= ENTITY_TYPES:
            raise ValueError("查询实体范围无效")
        expected = case.get("relevant_sources")
        expected_versions = case.get("expected_versions")
        if not isinstance(expected, list) or not isinstance(expected_versions, dict):
            raise ValueError("查询必须声明相关资料与其版本")
        if len(expected) != len(set(expected)) or set(expected) != set(expected_versions):
            raise ValueError("相关资料列表与版本标注不匹配")
        for key in expected:
            source = source_by_key.get(key)
            if (
                source is None
                or source["project_key"] != case["project_key"]
                or source["entity_type"] not in entity_types
                or expected_versions[key] != source["source_version"]
            ):
                raise ValueError("相关资料必须属于查询项目、实体范围且版本一致")
    return dataset


async def _seed_corpus(db, dataset: dict[str, Any]):
    owners: dict[str, User] = {}
    projects: dict[str, Project] = {}
    spaces: dict[str, WikiSpace] = {}
    for project_data in dataset["projects"]:
        project_key = project_data["key"]
        owner = User(
            id=_stable_id(f"owner:{project_key}"),
            username=f"retrieval-{project_key}",
            email=f"retrieval-{project_key}@example.test",
        )
        project = Project(
            id=_stable_id(f"project:{project_key}"),
            name=project_data["name"],
            key=f"R{project_key.upper()}",
            owner_id=owner.id,
        )
        space = WikiSpace(
            id=_stable_id(f"wiki-space:{project_key}"),
            project_id=project.id,
            name="retrieval benchmark",
        )
        db.add_all([owner, project, space])
        owners[project_key] = owner
        projects[project_key] = project
        spaces[project_key] = space
    await db.flush()

    source_by_key = {source["key"]: source for source in dataset["sources"]}
    source_ids: dict[str, uuid.UUID] = {}
    source_lookup: dict[str, dict[str, str]] = {}
    for source in dataset["sources"]:
        key = source["key"]
        source_id = _stable_id(f"source:{key}")
        source_ids[key] = source_id
        project_key = source["project_key"]
        entity_type = source["entity_type"]
        body = source.get("body", "")
        title = source.get("title", "")
        if entity_type == "work_item":
            row = WorkItem(
                id=source_id,
                project_id=projects[project_key].id,
                reporter_id=owners[project_key].id,
                title=title,
                description=body,
                revision=source.get("revision", 1),
            )
        elif entity_type == "requirement":
            # JR-M08: requirements are requirement-kind work items.
            row = WorkItem(
                id=source_id,
                project_id=projects[project_key].id,
                reporter_id=owners[project_key].id,
                title=title,
                description=body,
                type=WorkItemType.story.value,
                requirement_kind="functional",
                status=WorkItemStatus.needs_triage.value,
                revision=source.get("revision", 1),
            )
        elif entity_type == "wiki_page":
            row = WikiPage(
                id=source_id,
                space_id=spaces[project_key].id,
                author_id=owners[project_key].id,
                title=title,
                content=body,
            )
            db.add(row)
            await db.flush()
            db.add(WikiPageVersion(
                page_id=source_id,
                content=body,
                version_number=source["version_number"],
                edited_by=owners[project_key].id,
            ))
        else:
            target_key = source["target_key"]
            target = source_by_key[target_key]
            target_id = source_ids[target_key]
            row = Comment(
                id=source_id,
                entity_type=target["entity_type"],
                entity_id=target_id,
                author_id=owners[project_key].id,
                content=body,
            )
        db.add(row)
        source_lookup[str(source_id)] = {
            "key": key,
            "entity_type": entity_type,
            "project_key": project_key,
            "source_version": source["source_version"],
            "title": title or f"Comment on {source_by_key[source['target_key']]['entity_type']}",
        }
    await db.flush()
    return projects, source_lookup


class _NoEmbeddingProvider:
    """Make the existing hybrid no-embedding fallback deterministic/offline."""

    def __init__(self) -> None:
        pass

    async def generate_embedding(self, _text: str) -> list[float]:
        raise NotImplementedError


def _percentile(values: list[float], percentile: int) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(percentile * len(ordered) / 100) - 1)], 3)


def _source_manifest() -> dict[str, Any]:
    relative_paths = (
        "backend/app/search/service.py",
        "backend/app/search/schemas.py",
        "backend/evals/retrieval/runner.py",
        "backend/evals/datasets/retrieval/retrieval_v1.json",
    )
    files = {
        path: hashlib.sha256((REPO_ROOT / path).read_bytes()).hexdigest()
        for path in relative_paths
    }
    try:
        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True,
        ).strip()
        dirty = bool(subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=normal"],
            cwd=REPO_ROOT, text=True,
        ).strip())
    except (OSError, subprocess.CalledProcessError):
        head, dirty = None, None
    return {"git_head": head, "working_tree_dirty": dirty, "files": files}


async def run_benchmark(dataset: dict[str, Any]) -> dict[str, Any]:
    started_at = datetime.now(UTC)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as db:
            projects, source_lookup = await _seed_corpus(db, dataset)
            await db.commit()
            results_by_mode: dict[str, list[dict[str, Any]]] = {mode: [] for mode in SEARCH_MODES}

            for mode in SEARCH_MODES:
                patcher = (
                    patch.object(search_service, "EmbeddingService", _NoEmbeddingProvider)
                    if mode == "hybrid"
                    else None
                )
                if patcher is not None:
                    patcher.start()
                try:
                    for case in dataset["cases"]:
                        start = time.perf_counter()
                        results, _total, _retrieval_mode = await search_service.global_search(
                            db,
                            case["query"],
                            entity_types=set(case["entity_types"]),
                            project_id=projects[case["project_key"]].id,
                            limit=max(case["k"], 20),
                            search_type=mode,
                        )
                        latency_ms = (time.perf_counter() - start) * 1000
                        visible = results[:case["k"]]
                        source_records = [
                            source_lookup.get(str(item.entity_id)) for item in visible
                        ]
                        relevant = set(case["relevant_sources"])
                        returned_keys = [record["key"] for record in source_records if record]
                        if relevant:
                            recall = len(relevant.intersection(returned_keys)) / len(relevant)
                            empty_correct = None
                        else:
                            recall = None
                            empty_correct = not visible
                        citation_correct = sum(
                            1
                            for item, record in zip(visible, source_records, strict=True)
                            if record is not None
                            and item.entity_type == record["entity_type"]
                            and item.title == record["title"]
                        )
                        version_cited = sum(
                            1
                            for item, record in zip(visible, source_records, strict=True)
                            if record is not None
                            and getattr(item, "source_version", None) == record["source_version"]
                        )
                        leaks = [
                            record["key"]
                            for record in source_records
                            if record is not None and record["project_key"] != case["project_key"]
                        ]
                        results_by_mode[mode].append({
                            "case_id": case["id"],
                            "category": case["category"],
                            "query": case["query"],
                            "k": case["k"],
                            "relevant_sources": sorted(relevant),
                            "retrieved_sources": returned_keys,
                            "recall_at_k": round(recall, 4) if recall is not None else None,
                            "no_result_correct": empty_correct,
                            "result_count": len(visible),
                            "citation_identity_correct_count": citation_correct,
                            "citation_version_count": version_cited,
                            "permission_leaks": leaks,
                            "latency_ms": round(latency_ms, 3),
                        })
                finally:
                    if patcher is not None:
                        patcher.stop()

            mode_summaries: dict[str, Any] = {}
            for mode, case_results in results_by_mode.items():
                recall_cases = [r["recall_at_k"] for r in case_results if r["recall_at_k"] is not None]
                result_count = sum(r["result_count"] for r in case_results)
                citation_count = sum(r["citation_identity_correct_count"] for r in case_results)
                version_count = sum(r["citation_version_count"] for r in case_results)
                latencies = [r["latency_ms"] for r in case_results]
                category_recalls: dict[str, list[float]] = defaultdict(list)
                for record in case_results:
                    if record["recall_at_k"] is not None:
                        category_recalls[record["category"]].append(record["recall_at_k"])
                mode_summaries[mode] = {
                    "evaluated_queries": len(case_results),
                    "recall_queries": len(recall_cases),
                    "mean_recall_at_k": round(sum(recall_cases) / len(recall_cases), 4)
                    if recall_cases else None,
                    "recall_at_k_by_category": {
                        category: round(sum(values) / len(values), 4)
                        for category, values in sorted(category_recalls.items())
                    },
                    "no_result_accuracy": (
                        sum(r["no_result_correct"] is True for r in case_results)
                        / sum(r["no_result_correct"] is not None for r in case_results)
                        if any(r["no_result_correct"] is not None for r in case_results)
                        else None
                    ),
                    "citation_identity_accuracy": citation_count / result_count if result_count else None,
                    "citation_version_coverage": version_count / result_count if result_count else None,
                    "permission_leak_count": sum(len(r["permission_leaks"]) for r in case_results),
                    "latency_ms_p50": _percentile(latencies, 50),
                    "latency_ms_p95": _percentile(latencies, 95),
                }

            category_counts = Counter(case["category"] for case in dataset["cases"])
            return {
                "report_schema_version": "1.0",
                "run_id": str(uuid.uuid4()),
                "started_at": started_at.isoformat(),
                "finished_at": datetime.now(UTC).isoformat(),
                "dataset_id": dataset["dataset_id"],
                "dataset_version": dataset["schema_version"],
                "dataset_provenance": dataset["provenance"],
                "dataset_hash": _digest(dataset),
                "corpus": {
                    "source_count": len(dataset["sources"]),
                    "project_count": len(dataset["projects"]),
                    "query_count": len(dataset["cases"]),
                    "categories": dict(sorted(category_counts.items())),
                },
                "scope": {
                    "database": "isolated_in_memory_sqlite",
                    "embedding_mode": "disabled; hybrid measures keyword candidate fallback only",
                    "external_model_calls": 0,
                    "latency_scope": "search service call only; excludes corpus setup",
                    "source_version_returned_by_search_api": True,
                },
                "sources": _source_manifest(),
                "modes": mode_summaries,
                "cases": results_by_mode,
                "persistent_vector_index_trigger": {
                    "decision": "defer production decision",
                    "condition": (
                        "Evaluate an index when consented sanitized real queries show a repeatable recall@k gap, "
                        "especially for paraphrase/synonym cases, or measured corpus latency exceeds an agreed SLO."
                    ),
                    "reason": "This dataset is synthetic, small, and hybrid embeddings are intentionally disabled.",
                },
            }
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, help="JSON 报告路径（默认写入 eval-artifacts/）")
    args = parser.parse_args(argv)
    try:
        dataset = load_dataset(args.dataset)
        report = asyncio.run(run_benchmark(dataset))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    output = require_artifact_path(args.output) if args.output else timestamped_prefix("retrieval-eval").with_suffix(".json")
    output = require_artifact_path(output)
    if output.exists():
        parser.error("报告文件已存在；请使用新路径保留既有结果")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
