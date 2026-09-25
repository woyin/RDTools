"""Executable spec schemas, GWT parsing, and verification service (S01, R21)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.executable_spec import (
    AUTO_VERIFIABLE_ASSERTIONS,
    AssertionType,
    ExecutableSpec,
    SpecStatus,
)

_GWT_SPLIT = re.compile(
    r"^\s*(?:[Gg]iven|假设|假定)\s*[:：]?(?P<given>.+?)\s*"
    r"(?:[Ww]hen|当)\s*[:：]?(?P<when>.+?)\s*"
    r"(?:[Tt]hen|那么|则)\s*[:：]?(?P<then>.+?)\s*$"
)


def parse_gwt_text(text: str) -> dict[str, str]:
    """Parse free text into Given/When/Then clauses.

    Accepts English or Chinese GWT patterns ("Given X when Y then Z",
    "假设X当Y则Z"). Falls back to putting the whole text into the then-clause
    so a bare statement still forms a valid rule.
    """
    cleaned = " ".join((text or "").split())
    match = _GWT_SPLIT.match(cleaned)
    if match:
        return {
            "given_clause": match.group("given").strip(),
            "when_clause": match.group("when").strip(),
            "then_clause": match.group("then").strip(),
        }
    return {"given_clause": "", "when_clause": "", "then_clause": cleaned}


class ExecutableSpecCreate(BaseModel):
    rule_id: uuid.UUID | None = None
    given_clause: str = ""
    when_clause: str = ""
    then_clause: str
    assertion_type: AssertionType = AssertionType.manual_observation
    assertion_payload: dict | None = None
    auto_verifiable: bool = False

    def resolved_auto_verifiable(self) -> bool:
        return self.auto_verifiable or self.assertion_type in AUTO_VERIFIABLE_ASSERTIONS


class ExecutableSpecUpdate(BaseModel):
    given_clause: str | None = None
    when_clause: str | None = None
    then_clause: str | None = None
    assertion_type: AssertionType | None = None
    assertion_payload: dict | None = None
    auto_verifiable: bool | None = None


class ExecutableSpecResponse(BaseModel):
    id: uuid.UUID
    work_item_id: uuid.UUID
    rule_id: uuid.UUID
    given_clause: str
    when_clause: str
    then_clause: str
    assertion_type: str
    assertion_payload: dict | None
    auto_verifiable: bool
    status: str
    last_verified_at: datetime | None

    model_config = {"from_attributes": True}


def build_spec(work_item_id: uuid.UUID, data: ExecutableSpecCreate) -> ExecutableSpec:
    """Create a validated spec row (raises ValueError on invalid rules)."""
    spec = ExecutableSpec(
        work_item_id=work_item_id,
        rule_id=data.rule_id or uuid.uuid4(),
        given_clause=data.given_clause.strip(),
        when_clause=data.when_clause.strip(),
        then_clause=data.then_clause.strip(),
        assertion_type=(
            data.assertion_type.value
            if isinstance(data.assertion_type, AssertionType)
            else data.assertion_type
        ),
        assertion_payload=data.assertion_payload,
        auto_verifiable=data.resolved_auto_verifiable(),
    )
    spec.validate()
    return spec


async def list_specs_for_work_item(
    db: AsyncSession, work_item_id: uuid.UUID
) -> list[ExecutableSpec]:
    stmt = (
        select(ExecutableSpec)
        .where(ExecutableSpec.work_item_id == work_item_id)
        .order_by(ExecutableSpec.created_at)
    )
    return list((await db.execute(stmt)).scalars().all())


async def replace_specs_for_work_item(
    db: AsyncSession, work_item_id: uuid.UUID, specs: list[ExecutableSpecCreate]
) -> list[ExecutableSpec]:
    """Replace the full rule set of a work item, keeping stable rule_ids."""
    existing = {
        s.rule_id: s for s in await list_specs_for_work_item(db, work_item_id)
    }
    keep_ids: list[uuid.UUID] = []
    result: list[ExecutableSpec] = []
    for item in specs:
        candidate = build_spec(work_item_id, item)
        prior = existing.get(candidate.rule_id)
        if prior is None:
            db.add(candidate)
            result.append(candidate)
        else:
            # Update in place; preserve verification state for rules that
            # carry over unchanged (S01 stable rule_id semantics).
            unchanged = (
                prior.then_clause == candidate.then_clause
                and prior.given_clause == candidate.given_clause
                and prior.when_clause == candidate.when_clause
                and prior.assertion_type == candidate.assertion_type
            )
            prior.given_clause = candidate.given_clause
            prior.when_clause = candidate.when_clause
            prior.then_clause = candidate.then_clause
            prior.assertion_type = candidate.assertion_type
            prior.assertion_payload = candidate.assertion_payload
            prior.auto_verifiable = candidate.auto_verifiable
            if not unchanged:
                prior.status = SpecStatus.unverified.value
                prior.last_verified_at = None
            result.append(prior)
        keep_ids.append(candidate.rule_id)

    for old in existing.values():
        if old.rule_id not in keep_ids:
            await db.delete(old)
    if existing:
        # Flush deletes first so re-used rule_ids don't hit the unique index.
        await db.flush()
    await db.flush()
    return result


async def verify_spec(
    db: AsyncSession, spec_id: uuid.UUID, *, passed: bool
) -> ExecutableSpec | None:
    """Record a verification outcome for one rule (manual or automated)."""
    spec = await db.get(ExecutableSpec, spec_id)
    if spec is None:
        return None
    spec.status = SpecStatus.passed.value if passed else SpecStatus.failed.value
    spec.last_verified_at = datetime.now(timezone.utc)
    await db.flush()
    return spec


def summarize_verification(specs: list[ExecutableSpec]) -> dict:
    """DoD completion summary used by the review deck (R24) and metrics (M06)."""
    total = len(specs)
    passed = sum(1 for s in specs if s.status == SpecStatus.passed.value)
    failed = sum(1 for s in specs if s.status == SpecStatus.failed.value)
    auto = sum(1 for s in specs if s.auto_verifiable)
    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "unverified": total - passed - failed,
        "auto_verifiable": auto,
        "all_passed": total > 0 and passed == total,
    }


class SpecValidationError(ValueError):
    """Raised when a spec payload violates S01 validation rules."""


def parse_specs_from_payload(payload: list[dict] | list[str]) -> list[ExecutableSpecCreate]:
    """Accept either structured dicts or free-text criteria strings."""
    parsed: list[ExecutableSpecCreate] = []
    for raw in payload:
        if isinstance(raw, str):
            clauses = parse_gwt_text(raw)
            parsed.append(ExecutableSpecCreate(**clauses))
            continue
        if not isinstance(raw, dict):
            raise SpecValidationError(f"invalid spec entry: {raw!r}")
        merged = {**parse_gwt_text(str(raw.get("text", "")))}
        for key in ("given_clause", "when_clause", "then_clause"):
            if raw.get(key):
                merged[key] = str(raw[key])
        merged["assertion_type"] = raw.get("assertion_type", "manual_observation")
        merged["assertion_payload"] = raw.get("assertion_payload")
        merged["auto_verifiable"] = bool(
            raw.get("auto_verifiable", False)
            or raw.get("assertion_type", "manual_observation") in AUTO_VERIFIABLE_ASSERTIONS
        )
        if raw.get("rule_id"):
            merged["rule_id"] = raw["rule_id"]
        parsed.append(ExecutableSpecCreate(**merged))
    return parsed


def spec_payload_valid(spec: ExecutableSpecCreate, *_: object) -> bool:
    return bool(spec.then_clause.strip())
