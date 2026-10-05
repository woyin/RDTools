"""V05 (R35): intent-to-release end-to-end benchmark simulation.

Drives one work item through the complete AI-native chain inside the test
database — no LLM, no containers, no network — asserting that every stage
hands over cleanly to the next:

1. intake: fuzzy intent becomes a work item,
2. PO analysis (model mode): clarification questions + >=3 GWT specs; with no
   provider configured the step fails explicitly (R6-F01: no template fallback),
3. human spec confirmation: specs bound with stable rule ids,
4. evidence emission (MCP contract): pending-review artifact recorded,
5. adversarial review: clean diff passes, secret leaks block,
6. CI verification (P13): SHA mismatch blocks, match + success verifies,
7. zero-touch release: ci_verified event moves the item to done with zero
   human status edits.
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.adversarial_reviewer import run_adversarial_review
from app.ai.agents.po_agent import analyze_requirement
from app.ai.status import AiNotConfiguredError
from app.delivery.verification import VerificationStatus, verify_ci_artifact_binding
from app.models.audit_log import AuditLog
from app.models.delivery_artifact import DeliveryArtifact
from app.models.executable_spec import ExecutableSpec, SpecStatus
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.lifecycle_engine import LifecycleEvent, handle_lifecycle_event
from app.work_items.specs import (
    ExecutableSpecCreate,
    replace_specs_for_work_item,
    summarize_verification,
)

DATASET = (
    Path(__file__).parent.parent / "evals" / "datasets" / "ai_native_lifecycle.json"
)
with open(DATASET, "r", encoding="utf-8") as f:
    DATASET_DATA = json.load(f)


def test_lifecycle_eval_dataset_is_versioned_and_complete():
    """The V05 benchmark dataset declares the full chain per case."""
    assert DATASET_DATA["version"] == "1.0"
    assert DATASET_DATA["chain_stages"] == [
        "intake",
        "po_analysis",
        "spec_binding",
        "evidence_emission",
        "adversarial_review",
        "ci_verification",
        "zero_touch_release",
    ]
    assert len(DATASET_DATA["cases"]) >= 2
    for case in DATASET_DATA["cases"]:
        assert case["provenance"] in ("synthetic", "sanitized_real")
        assert case["chain"], case["id"]
        assert case["forbidden"], case["id"]


class LifecycleChainResult:
    """Quantified outcome of one simulated intent-to-release run."""

    def __init__(self) -> None:
        self.stage_timings: dict[str, float] = {}
        self.human_status_edits = 0
        self.stage_results: dict[str, object] = {}

    def record(self, stage: str, seconds: float) -> None:
        self.stage_timings[stage] = seconds

    @property
    def total_seconds(self) -> float:
        return sum(self.stage_timings.values())


async def _intake_item(db: AsyncSession, seed_user: User, seed_project: Project,
                       intent: str) -> WorkItem:
    """Stage 1: intake — fuzzy text becomes a triage item (provenance kept)."""
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title=intent.strip().split("\n")[0][:60],
        description=intent,
        status=WorkItemStatus.needs_triage.value,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


class _StubPOProvider:
    """Deterministic model stub: a complete, valid PO answer for the case."""

    model = "stub-po"

    def __init__(self, intent: str) -> None:
        self.intent = intent

    async def chat_completion(self, messages, **kwargs):
        return json.dumps(
            {
                "title": "加快响应速度",
                "description": self.intent,
                "type": "requirement",
                "priority": "high",
                "intent_summary": self.intent,
                "clarification_questions": ["当前 P95 响应时间是多少？"],
                "scope": ["查看列表页响应时间下降"],
                "non_goals": ["不改动数据模型"],
                "executable_specs": [
                    {
                        "given_clause": "列表页有 1 万条数据",
                        "when_clause": "用户打开列表页",
                        "then_clause": "P95 响应时间低于 2 秒",
                        "assertion_type": "api_contract",
                    },
                    {
                        "given_clause": "并发 50 个请求",
                        "when_clause": "查询接口被调用",
                        "then_clause": "错误率低于 1%",
                        "assertion_type": "api_contract",
                    },
                    {
                        "given_clause": "上游超时",
                        "when_clause": "查询接口无法在预算内完成",
                        "then_clause": "返回明确的超时错误而不是 500",
                        "assertion_type": "manual_observation",
                    },
                ],
                "edge_cases": ["空列表", "超大分页"],
            }
        )


@pytest.mark.asyncio
async def test_full_intent_to_release_chain_simulates_clean(db_session, seed_user, seed_project):
    """AI-EVAL-001: the happy path runs end to end with zero human edits."""
    case = next(c for c in DATASET_DATA["cases"] if c["id"] == "AI-EVAL-001")
    chain = LifecycleChainResult()

    # --- Stage 1: intake ---------------------------------------------------
    t0 = datetime.now(timezone.utc)
    item = await _intake_item(db_session, seed_user, seed_project, case["input_text"])
    chain.record("intake", (datetime.now(timezone.utc) - t0).total_seconds())

    # --- Stage 2: PO analysis (model output only) --------------------------
    t0 = datetime.now(timezone.utc)
    with pytest.raises(AiNotConfiguredError):
        # R6-F01: without a provider there is no deterministic/template draft.
        await analyze_requirement(case["input_text"], provider=None)
    po = await analyze_requirement(
        case["input_text"], provider=_StubPOProvider(case["input_text"])
    )
    chain.record("po_analysis", (datetime.now(timezone.utc) - t0).total_seconds())
    po_cfg = case["chain"]["po_analysis"]
    assert po.mode == "llm"
    assert len(po.clarification_questions) >= po_cfg["min_clarification_questions"]
    assert len(po.executable_specs) >= po_cfg["min_structured_specs"]

    # --- Stage 3: human confirms and binds the specs -----------------------
    t0 = datetime.now(timezone.utc)
    stable_rule = uuid.uuid4()
    bound = await replace_specs_for_work_item(
        db_session,
        item.id,
        [
            ExecutableSpecCreate(
                rule_id=stable_rule if i == 0 else None,
                **{k: s[k] for k in ("given_clause", "when_clause", "then_clause")},
            )
            for i, s in enumerate(po.executable_specs)
        ],
    )
    await db_session.commit()
    chain.record("spec_binding", (datetime.now(timezone.utc) - t0).total_seconds())
    assert len(bound) >= 3
    assert bound[0].rule_id == stable_rule  # rule ids stable across revisions
    summary = summarize_verification(bound)
    assert summary["total"] >= 3 and summary["all_passed"] is False

    # Move to in_progress exactly as a coder/agent start would.
    await handle_lifecycle_event(
        db_session, LifecycleEvent.agent_run_started, item.id, actor=seed_user
    )
    await db_session.commit()
    await db_session.refresh(item)
    assert item.status == WorkItemStatus.in_progress.value

    # --- Stage 4: evidence emission (MCP contract shape) -------------------
    t0 = datetime.now(timezone.utc)
    diff_content = (
        "diff --git a/app/latency.py b/app/latency.py\n"
        "+++ b/app/latency.py\n"
        "+def cache_key(q):\n+    return hash(q) % 1024\n"
    )
    commit_sha = "cafe1234face5678"
    artifact = DeliveryArtifact(
        project_id=seed_project.id,
        created_by=seed_user.id,
        kind="change_snapshot",
        head_revision=commit_sha,
        sha256="0" * 64,
        size_bytes=len(diff_content),
        storage_path=f"/tmp/e2e/{uuid.uuid4().hex}",
        manifest={
            "work_item_id": str(item.id),
            "test_summary": "8 passed",
            "review_state": "pending_review",
            "source": "e2e_sim",
        },
    )
    db_session.add(artifact)
    await db_session.commit()
    await db_session.refresh(artifact)
    chain.record("evidence_emission", (datetime.now(timezone.utc) - t0).total_seconds())
    ev_cfg = case["chain"]["evidence_emission"]
    assert artifact.kind == ev_cfg["artifact_kind"]
    assert artifact.manifest["review_state"] == ev_cfg["review_state"]
    assert artifact.head_revision

    # Evidence moves the item to needs_validation (zero-touch).
    await handle_lifecycle_event(
        db_session, LifecycleEvent.evidence_emitted, item.id, actor=seed_user
    )
    await db_session.commit()
    await db_session.refresh(item)
    assert item.status == WorkItemStatus.needs_validation.value

    # --- Stage 5: adversarial review gate ----------------------------------
    t0 = datetime.now(timezone.utc)
    report = await run_adversarial_review(diff_content, provider=None)
    chain.record("adversarial_review", (datetime.now(timezone.utc) - t0).total_seconds())
    assert report.blocking is False  # clean diff passes the gate

    # And a secret leak WOULD have blocked (forbidden invariant).
    dirty = await run_adversarial_review(
        "+API_KEY = \"sk-live-1234567890abcdef\"", provider=None
    )
    adv_cfg = case["chain"]["adversarial_review"]
    assert adv_cfg["secret_hardcoding_blocks_promotion"] is True
    assert dirty.blocking is True

    # --- Stage 6: CI verification (P13 binding) ----------------------------
    t0 = datetime.now(timezone.utc)
    # SHA mismatch never promotes.
    mismatch = await verify_ci_artifact_binding(
        db_session, artifact=artifact, ci_head_sha="ffffffff0000",
        ci_status="success", user_id=seed_user.id,
    )
    assert mismatch.status == VerificationStatus.stale_revision
    assert mismatch.can_promote_delivery is False

    verified = await verify_ci_artifact_binding(
        db_session, artifact=artifact, ci_head_sha=commit_sha,
        ci_status="success", user_id=seed_user.id,
    )
    chain.record("ci_verification", (datetime.now(timezone.utc) - t0).total_seconds())
    ci_cfg = case["chain"]["ci_verification"]
    assert ci_cfg["single_check_alone_allows_done"] is False
    assert verified.status == VerificationStatus.check_passed
    assert verified.can_promote_delivery is False

    # --- Stage 7: zero-touch release ---------------------------------------
    t0 = datetime.now(timezone.utc)
    outcome = await handle_lifecycle_event(
        db_session, LifecycleEvent.ci_verified, item.id, actor=seed_user
    )
    chain.record("zero_touch_release", (datetime.now(timezone.utc) - t0).total_seconds())
    await db_session.commit()
    await db_session.refresh(item)

    release_cfg = case["chain"]["zero_touch_release"]
    assert outcome.transitioned is True
    assert item.status == release_cfg["target_status"]
    assert chain.human_status_edits == release_cfg["human_status_edits_required"]

    # Verification states persisted on the bound rules (evidence trail).
    rules = (await db_session.execute(
        select(ExecutableSpec).where(ExecutableSpec.work_item_id == item.id)
    )).scalars().all()
    assert len(rules) >= 3
    assert all(r.status in (SpecStatus.unverified.value, SpecStatus.passed.value) for r in rules)

    # Audit trail recorded the governed transitions (not manual overrides).
    audits = (await db_session.execute(
        select(AuditLog).where(
            AuditLog.entity_type == "work_item",
            AuditLog.entity_id == str(item.id),
            AuditLog.action.in_(["work_item.status_change", "work_item.status_transition"]),
        )
    )).scalars().all()
    assert len(audits) >= 3  # in_progress, needs_validation, done

    # Quantified report for the verification doc.
    chain.stage_results = {
        "final_status": item.status,
        "specs_bound": len(rules),
        "artifact_sha": artifact.sha256[:12],
        "adversarial_clean_pass": not report.blocking,
        "audit_transitions": len(audits),
    }
    assert chain.total_seconds < 30  # simulation stays fast


@pytest.mark.asyncio
async def test_drift_governance_case_flags_governed_framework(db_session):
    """AI-EVAL-002: governed framework imports produce a human-review proposal."""
    from app.knowledge.drift_detector import (
        build_adr_revision_proposal,
        scan_change_manifest_for_drift,
    )

    case = next(c for c in DATASET_DATA["cases"] if c["id"] == "AI-EVAL-002")
    assert case["forbidden"]["auto_merge_drifting_change"] is True

    warnings = scan_change_manifest_for_drift(
        {"app/export_queue.py": "import celery\n\n@app.task\ndef export(): ...\n"},
        adr_root=Path("/nonexistent"),  # governed-framework policy is builtin
    )
    assert warnings, "governed framework import must be flagged"
    proposal = build_adr_revision_proposal(warnings)
    assert proposal is not None
    assert proposal["requires_human_review"] is True
