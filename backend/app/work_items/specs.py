"""Executable spec schemas, GWT parsing, and verification service (S01, R21)."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationInfo, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.executable_spec import (
    AUTO_VERIFIABLE_ASSERTIONS,
    SUPPORTED_AUTOMATED_ASSERTIONS,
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


NonEmptyText = Annotated[str, StringConstraints(min_length=1)]


class AssertionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class UnitTestAssertion(AssertionPayload):
    # References trusted project configuration; never a model-supplied command.
    check_id: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
    test_ids: list[NonEmptyText] = Field(min_length=1)


class APIContractAssertion(AssertionPayload):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"] = "GET"
    path: Annotated[str, StringConstraints(pattern=r"^/([^/\\\s][^\\\s]*)?$")]
    expected: int = Field(ge=100, le=599)


class RegexOutputAssertion(AssertionPayload):
    pattern: NonEmptyText

    @field_validator("pattern")
    @classmethod
    def valid_pattern(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError("invalid assertion regex") from exc
        return value


class ManualObservationAssertion(AssertionPayload):
    instructions: NonEmptyText


_ASSERTION_SCHEMAS: dict[str, type[AssertionPayload]] = {
    "unit_test": UnitTestAssertion,
    "api_contract": APIContractAssertion,
    "regex_output": RegexOutputAssertion,
    "manual_observation": ManualObservationAssertion,
}


class ExecutableSpecCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_id: uuid.UUID | None = None
    given_clause: str = ""
    when_clause: str = ""
    then_clause: str
    assertion_type: AssertionType = AssertionType.manual_observation
    assertion_payload: dict | None = None
    auto_verifiable: bool = False
    verification_method: Literal["manual", "automated"] | None = None

    @field_validator("assertion_payload")
    @classmethod
    def valid_payload(cls, value: dict | None, info: ValidationInfo) -> dict | None:
        assertion_type = info.data.get("assertion_type")
        if value is None or assertion_type is None:
            return value
        return _ASSERTION_SCHEMAS[assertion_type].model_validate(value).model_dump()

    def resolved_auto_verifiable(self) -> bool:
        return (
            self.verification_method != "manual"
            and self.assertion_payload is not None
            and self.assertion_type in SUPPORTED_AUTOMATED_ASSERTIONS
        )


class ExecutableSpecUpdate(BaseModel):
    given_clause: str | None = None
    when_clause: str | None = None
    then_clause: str | None = None
    assertion_type: AssertionType | None = None
    assertion_payload: dict | None = None
    auto_verifiable: bool | None = None
    verification_method: Literal["manual", "automated"] | None = None


class ExecutableSpecResponse(BaseModel):
    id: uuid.UUID
    work_item_id: uuid.UUID
    rule_id: uuid.UUID
    rule_version: int
    content_hash: str | None
    verification_method: str
    verification_unavailable_reason: str | None
    given_clause: str
    when_clause: str
    then_clause: str
    assertion_type: str
    assertion_payload: dict | None
    auto_verifiable: bool
    status: str
    last_verified_at: datetime | None

    model_config = {"from_attributes": True}


class ExecutableSpecSetResponse(BaseModel):
    work_item_id: uuid.UUID
    work_item_revision: int
    rule_set_hash: str
    legacy_acceptance_criteria: str | None
    specs: list[ExecutableSpecResponse]
    operation_id: str | None = None


class ExecutableSpecSetReplaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_work_item_revision: int = Field(ge=1)
    expected_rule_set_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    operation_id: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    specs: list[ExecutableSpecCreate] = Field(max_length=200)


class ManualSpecVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_work_item_revision: int = Field(ge=1)
    expected_rule_set_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    operation_id: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    passed: bool


def executable_spec_set_hash(specs: list[ExecutableSpec]) -> str:
    """Hash the versioned rule contract, independent of DB row ordering."""
    entries = [
        {
            "rule_id": str(spec.rule_id),
            "rule_version": spec.rule_version,
            "content_hash": spec.content_hash or _legacy_spec_hash(spec),
        }
        for spec in specs
    ]
    canonical = json.dumps(
        entries,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _legacy_spec_hash(spec: ExecutableSpec) -> str:
    """Give pre-versioning rules a stable digest without claiming validation."""
    canonical = json.dumps(
        {
            "given": spec.given_clause,
            "when": spec.when_clause,
            "then": spec.then_clause,
            "type": spec.assertion_type,
            "payload": spec.assertion_payload,
            "verification_method": spec.verification_method,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_spec(work_item_id: uuid.UUID, data: ExecutableSpecCreate) -> ExecutableSpec:
    """Create a validated spec row (raises ValueError on invalid rules)."""
    if (data.auto_verifiable or data.verification_method == "automated") and (
        data.assertion_type not in AUTO_VERIFIABLE_ASSERTIONS
    ):
        raise ValueError("automatic verification requires a machine-readable assertion_type")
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
        verification_method=data.verification_method or (
            "automated" if data.assertion_type in AUTO_VERIFIABLE_ASSERTIONS else "manual"
        ),
        rule_version=1,
    )
    spec.validate()
    # v1 trims only clause edges; internal whitespace and payload strings are
    # significant. Sorted JSON keys ignore mapping order, never list order.
    canonical = json.dumps({
        "schema": 1,
        "given": spec.given_clause,
        "when": spec.when_clause,
        "then": spec.then_clause,
        "type": spec.assertion_type,
        "payload": spec.assertion_payload,
        "verification_method": spec.verification_method,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    spec.content_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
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
            unchanged = prior.content_hash == candidate.content_hash
            prior.given_clause = candidate.given_clause
            prior.when_clause = candidate.when_clause
            prior.then_clause = candidate.then_clause
            prior.assertion_type = candidate.assertion_type
            prior.assertion_payload = candidate.assertion_payload
            prior.auto_verifiable = candidate.auto_verifiable
            prior.verification_method = candidate.verification_method
            prior.content_hash = candidate.content_hash
            if not unchanged:
                prior.rule_version += 1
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
    """Record a manual outcome; booleans cannot attest an automated check."""
    spec = await db.get(ExecutableSpec, spec_id)
    if spec is None:
        return None
    if spec.verification_method != "manual":
        raise ValueError("automatic verification requires a version-bound execution receipt")
    if not spec.content_hash:
        raise ValueError("legacy rule must be revalidated before verification")
    spec.status = SpecStatus.passed.value if passed else SpecStatus.failed.value
    spec.last_verified_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await db.flush()
    return spec


def summarize_verification(
    specs: Sequence[ExecutableSpec | ExecutableSpecResponse],
) -> dict:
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
            parsed.append(ExecutableSpecCreate.model_validate(clauses))
            continue
        if not isinstance(raw, dict):
            raise SpecValidationError(f"invalid spec entry: {raw!r}")
        merged: dict[str, object] = {**parse_gwt_text(str(raw.get("text", "")))}
        for key in ("given_clause", "when_clause", "then_clause"):
            if raw.get(key):
                merged[key] = str(raw[key])
        merged["assertion_type"] = raw.get("assertion_type", "manual_observation")
        merged["assertion_payload"] = raw.get("assertion_payload")
        merged["auto_verifiable"] = raw.get("auto_verifiable", False)
        merged["verification_method"] = raw.get("verification_method")
        if raw.get("rule_id"):
            merged["rule_id"] = raw["rule_id"]
        parsed.append(ExecutableSpecCreate.model_validate(merged))
    return parsed


def spec_payload_valid(spec: ExecutableSpecCreate, *_: object) -> bool:
    try:
        build_spec(uuid.uuid4(), spec)
    except ValueError:
        return False
    return True
