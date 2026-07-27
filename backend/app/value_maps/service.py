"""Build derived value realization maps from existing work items."""

from __future__ import annotations

import re
from collections import OrderedDict, defaultdict
from datetime import date

from app.models.requirement import Requirement
from app.models.work_item import WorkItem
from app.value_maps.schemas import (
    ValueMapLink,
    ValueMapNode,
    ValueMapResponse,
    ValueMapStage,
    ValueMapSummary,
)

DEFAULT_OUTCOME = "未归类价值目标"

STAGES = [
    ValueMapStage(key="discover", label="识别价值", description="待整理、评审中的想法和问题"),
    ValueMapStage(key="plan", label="规划方案", description="已准备进入计划或排期的事项"),
    ValueMapStage(key="build", label="交付中", description="正在实施的需求、任务和缺陷"),
    ValueMapStage(key="validate", label="验证价值", description="等待验收、测试或业务验证的事项"),
    ValueMapStage(key="realized", label="已实现", description="已完成或关闭，可沉淀价值证据"),
]

_STAGE_BY_STATUS = {
    "needs_triage": "discover",
    "needs_review": "discover",
    "ready_for_planning": "plan",
    "in_progress": "build",
    "needs_validation": "validate",
    "done": "realized",
    "closed": "realized",
}

_PRIORITY_WEIGHT = {
    "critical": 5.0,
    "high": 3.0,
    "medium": 2.0,
    "low": 1.0,
}

_TAG_SPLIT_RE = re.compile(r"[,;，；\n]+")


def _parse_tags(tags: str | None) -> dict[str, list[str]]:
    parsed: dict[str, list[str]] = defaultdict(list)
    if not tags:
        return parsed
    for raw_part in _TAG_SPLIT_RE.split(tags):
        part = raw_part.strip()
        if not part:
            continue
        if ":" not in part:
            parsed["tag"].append(part)
            continue
        key, value = part.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if value:
            parsed[key].append(value)
    return parsed


def _outcome_for(item: WorkItem) -> str:
    tags = _parse_tags(item.tags)
    for key in ("value", "outcome", "goal"):
        if tags.get(key):
            return tags[key][0]
    return DEFAULT_OUTCOME


def _unique(values: list[str]) -> list[str]:
    return list(OrderedDict((value, None) for value in values).keys())


def _stage_for(status: str | None) -> str:
    return _STAGE_BY_STATUS.get(status or "", "discover")


def _is_at_risk(item: WorkItem) -> bool:
    if item.priority == "critical" or bool(item.risk):
        return True
    if item.due_date and item.due_date < date.today() and item.status not in {"done", "closed"}:
        return True
    return False


def _weighted_value(item: WorkItem) -> float:
    progress = max(0.0, min(100.0, float(item.completion_percentage or 0.0))) / 100.0
    return round(_PRIORITY_WEIGHT.get(item.priority or "medium", 2.0) * progress, 2)


def build_value_map(
    project_id,
    items: list[WorkItem],
    outcome_filter: str | None = None,
    requirements: list[Requirement] | None = None,
) -> ValueMapResponse:
    """Build a value-realization map grouping work items by business outcome.

    Items are bucketed into outcome groups (from tags/requirements), then mapped
    onto value-realization stages (discover -> plan -> build -> validate ->
    realized) based on workflow status. Returns nodes (outcomes + work items)
    and links connecting each work item to its outcome, plus per-outcome
    progress, weighted value, and at-risk counts.
    """
    requirement_by_work_item = {requirement.work_item_id: requirement for requirement in requirements or [] if requirement.work_item_id}
    outcomes_in_order = _unique([_outcome_for(item) for item in items])
    filtered_items = [item for item in items if not outcome_filter or _outcome_for(item) == outcome_filter]

    outcome_groups: OrderedDict[str, list[WorkItem]] = OrderedDict()
    for item in filtered_items:
        outcome_groups.setdefault(_outcome_for(item), []).append(item)

    nodes: list[ValueMapNode] = []
    links: list[ValueMapLink] = []

    for outcome, outcome_items in outcome_groups.items():
        outcome_id = f"outcome:{outcome}"
        metrics = _unique([
            metric
            for item in outcome_items
            for metric in _parse_tags(item.tags).get("metric", [])
        ])
        personas = _unique([
            persona
            for item in outcome_items
            for persona in _parse_tags(item.tags).get("persona", [])
        ])
        ba_type_counts: dict[str, int] = {}
        for item in outcome_items:
            requirement = requirement_by_work_item.get(item.id)
            parsed_requirement_tags = _parse_tags(item.tags).get("requirement_type", [])
            requirement_type = requirement.type if requirement else (parsed_requirement_tags[0] if parsed_requirement_tags else None)
            if requirement_type:
                ba_type_counts[requirement_type] = ba_type_counts.get(requirement_type, 0) + 1
        nodes.append(
            ValueMapNode(
                id=outcome_id,
                type="outcome",
                title=outcome,
                outcome=outcome,
                stage="outcome",
                metrics=metrics,
                personas=personas,
                item_count=len(outcome_items),
                realized_count=sum(1 for item in outcome_items if _stage_for(item.status) == "realized"),
                at_risk_count=sum(1 for item in outcome_items if _is_at_risk(item)),
                weighted_value=round(sum(_weighted_value(item) for item in outcome_items), 2),
                progress=round(sum(float(item.completion_percentage or 0.0) for item in outcome_items) / len(outcome_items), 1),
                ba_type_counts=ba_type_counts,
            )
        )
        for item in outcome_items:
            node_id = f"work-item:{item.id}"
            parsed_tags = _parse_tags(item.tags)
            requirement = requirement_by_work_item.get(item.id)
            parsed_requirement_types = parsed_tags.get("requirement_type", [])
            requirement_type = requirement.type if requirement else (parsed_requirement_types[0] if parsed_requirement_types else None)
            nodes.append(
                ValueMapNode(
                    id=node_id,
                    type="work_item",
                    title=item.title,
                    outcome=outcome,
                    stage=_stage_for(item.status),
                    status=item.status,
                    priority=item.priority,
                    work_item_type=item.type,
                    progress=round(float(item.completion_percentage or 0.0), 1),
                    risk=item.risk,
                    metrics=_unique(parsed_tags.get("metric", [])),
                    personas=_unique(parsed_tags.get("persona", [])),
                    due_date=item.due_date,
                    item_count=1,
                    realized_count=1 if _stage_for(item.status) == "realized" else 0,
                    at_risk_count=1 if _is_at_risk(item) else 0,
                    weighted_value=_weighted_value(item),
                    requirement_id=requirement.id if requirement else None,
                    requirement_type=requirement_type,
                )
            )
            links.append(
                ValueMapLink(
                    id=f"{outcome_id}->{node_id}",
                    source=outcome_id,
                    target=node_id,
                    label="支撑",
                )
            )

    total = len(filtered_items)
    realized = sum(1 for item in filtered_items if _stage_for(item.status) == "realized")
    validation = sum(1 for item in filtered_items if _stage_for(item.status) == "validate")
    at_risk = sum(1 for item in filtered_items if _is_at_risk(item))
    avg_progress = round(sum(float(item.completion_percentage or 0.0) for item in filtered_items) / total, 1) if total else 0.0
    weighted = round(sum(_weighted_value(item) for item in filtered_items), 2)

    return ValueMapResponse(
        project_id=project_id,
        outcome_filter=outcome_filter,
        stages=STAGES,
        nodes=nodes,
        links=links,
        summary=ValueMapSummary(
            total_items=total,
            realized_items=realized,
            validation_items=validation,
            at_risk_items=at_risk,
            average_progress=avg_progress,
            weighted_value=weighted,
            realization_rate=round(realized / total, 3) if total else 0.0,
        ),
        available_outcomes=outcomes_in_order,
    )
