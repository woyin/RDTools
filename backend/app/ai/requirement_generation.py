"""Shared requirement candidate construction; formal adoption stays in its writer."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import re
from typing import Any

from app.work_items.hierarchy import allowed_direct_child_types


def construct_children(output: dict, parent_type: str) -> dict:
    allowed = allowed_direct_child_types(parent_type)
    rows = output.get('items')
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return output  # The owning draft schema rejects malformed output.
    candidate = deepcopy(output)
    changes = []
    if len(allowed) == 1:
        forced = next(iter(allowed))
        for row in candidate['items']:
            if row.get('type') != forced:
                changes.append({'id': row.get('id'), 'field': 'type', 'model_value': row.get('type'), 'program_value': forced, 'source': 'work_item_hierarchy'})
            row['type'] = forced
    if changes:
        candidate['_generation'] = {**candidate.get('_generation', {}), 'original_candidate': deepcopy(output), 'program_assignments': changes}
    return candidate


from fastapi import HTTPException


class RequirementGenerationError(HTTPException):
    """Safe, actionable failure; no partial draft or formal item is returned."""
    def __init__(self, codes: list[str]):
        self.codes = codes
        super().__init__(502, {'code': 'ai_invalid_requirement_generation', 'errors': codes,
                             'message': '生成结果未通过校验，原始输入保留，请修改或重试。'})


def source_strings(source: object) -> list[str]:
    if isinstance(source, str):
        return [source]
    if isinstance(source, dict):
        return [s for value in source.values() for s in source_strings(value)]
    if isinstance(source, list):
        return [s for value in source for s in source_strings(value)]
    return []


# R4-S01~S03: deterministic no-source-rule gate. A fact-marked permission,
# prohibition, exception or scope statement must be anchored in the quotes it
# cites; whatever cannot be found in the original text is demoted to a pending
# question, never silently kept as an adoptable acceptance criterion.
_RULE_MARKER = re.compile(r'(不得|不能|不可|不受|禁止|无法|无需|只能|只允许|只限|仅限|仅适用于|仅适用|仅当|仅有|除非|不适用于|不适用|必须|须先|方可|才可|才允许)')
_RULE_STATEMENT = re.compile(r'((?:' + _RULE_MARKER.pattern + r')|可以|能够|允许|有权|[\u4e00-\u9fff]可[\u4e00-\u9fff])')
_RULE_STRIPPED = re.compile(r'[\s，。；：、！？（）()【】\[\]{}“”"\'‘’·…—\-,.:;!?<>《》]')
_MIN_RULE_CHECK_LEN = 12
_MIN_RULE_COVERAGE = 0.65


def _rule_normalized(text: object) -> str:
    return _RULE_STRIPPED.sub('', text) if isinstance(text, str) else ''


def _masked_coverage(text: str, corpora: list[str], min_match: int = 2) -> float:
    """Share of text covered by greedy longest common substrings with corpora."""
    remaining, covered = text, 0
    while remaining:
        best = 0
        for size in range(len(remaining), min_match - 1, -1):
            if any(remaining[:size] in corpus for corpus in corpora):
                best = size
                break
        if not best:
            break
        covered += best
        remaining = remaining[best:]
    return covered / len(text) if text else 1.0


def _polarity_flip(text: str, corpora: list[str]) -> bool:
    """True when the text asserts a positive form the quotes state negated."""
    corpus_bigrams = {corpus[i:i + 2] for corpus in corpora for i in range(len(corpus) - 1)}
    for i in range(len(text) - 1):
        if text[i:i + 2] in corpus_bigrams:
            continue
        if text[i] in '已可会应须要将能' and any(negator + text[i + 1] in corpus_bigrams for negator in '不未非无'):
            return True
    return False


def _rule_statement(text: str) -> bool:
    return bool(_RULE_STATEMENT.search(text))


@dataclass(frozen=True)
class _ProtocolContext:
    """Read-only inputs shared by every row projection of one candidate."""

    kind: str
    spec: Any
    quote_by_id: dict
    ids: set
    rule_checks: dict
    covered: set
    positions: list


@dataclass
class _RowProjection:
    """Accumulators for the criteria projected out of one candidate row."""

    texts: list = field(default_factory=list)
    mappings: list = field(default_factory=list)
    pending: list = field(default_factory=list)


def _rows_carry_local_facts(local_rows: list) -> bool:
    """Every local row must own at least one fact before lifting is attempted."""
    return bool(
        local_rows
        and all(
            isinstance(r, dict) and isinstance(r.get('source_facts'), list) and r['source_facts']
            for r in local_rows
        )
    )


def _local_fact_ids(local_facts: list) -> list:
    """Per-row fact IDs must exist, be non-empty and be unique before lifting."""
    local_ids = [f.get('id') for f in local_facts if isinstance(f, dict)]
    if len(local_ids) != len(local_facts):
        raise RequirementGenerationError(['fact_id'])
    if any(not isinstance(i, str) or not i for i in local_ids):
        raise RequirementGenerationError(['fact_id'])
    if len(set(local_ids)) != len(local_ids):
        raise RequirementGenerationError(['fact_id'])
    return local_ids


def _lift_one_row(row: dict, index: int, lifted: list) -> None:
    """Lift one row's facts, rewriting only that row's own references."""
    local_facts = row.pop('source_facts')
    mapping = {i: f'row{index + 1}:{i}' for i in _local_fact_ids(local_facts)}
    lifted.extend({**f, 'id': mapping[f['id']]} for f in local_facts)
    local_criteria = row.get('criteria')
    for criterion in local_criteria if isinstance(local_criteria, list) else []:
        if isinstance(criterion, dict) and isinstance(criterion.get('fact_ids'), list):
            if any(not isinstance(ref, str) or ref not in mapping for ref in criterion['fact_ids']):
                raise RequirementGenerationError(['criterion_reference'])
            criterion['fact_ids'] = [mapping[ref] for ref in criterion['fact_ids']]


def _lift_row_facts(result: dict, kind: str, protocol_assignments: list) -> None:
    """Namespace per-row fact IDs when lifting them to the protocol root."""
    if 'source_facts' in result or kind not in {'create', 'split'}:
        return
    local_rows = result.get('requirements' if kind == 'create' else 'items')
    if not isinstance(local_rows, list) or not _rows_carry_local_facts(local_rows):
        return
    lifted = []
    for index, row in enumerate(local_rows):
        _lift_one_row(row, index, lifted)
    result['source_facts'] = lifted
    protocol_assignments.append({'field': 'source_facts', 'source': 'protocol_adapter',
                                 'model_path': 'rows.source_facts', 'id_scope': 'per_row'})


def _require_facts(result: dict) -> list:
    """A protocol candidate must carry between one and a hundred source facts."""
    facts = result.get('source_facts')
    if not isinstance(facts, list) or not facts or len(facts) > 100:
        raise RequirementGenerationError(['source_facts'])
    return facts


def _quote_index(facts: list) -> dict:
    """Map each fact ID to the quote it claims as its source."""
    return {fact['id']: fact['quote'] for fact in facts
            if isinstance(fact, dict) and isinstance(fact.get('id'), str)
            and isinstance(fact.get('quote'), str)}


def _canonical_binding_path(path: str, source: dict) -> str:
    """Root-only shorthand names exactly one trusted work_item scope."""
    if path in {'id', 'type', 'priority', 'revision'} and path not in source:
        return f'work_item.{path}'
    return path


def _conflicting_binding_values(binding: dict) -> bool:
    """A binding that carries both value keys must agree with itself."""
    if 'value' not in binding or 'original_value' not in binding:
        return False
    return (
        type(binding['value']) is not type(binding['original_value'])
        or binding['value'] != binding['original_value']
    )


def _validate_binding(index: int, binding: dict, source: dict,
                      protocol_assignments: list, errors: list) -> None:
    """One binding must name one original work_item scalar and keep its value."""
    from app.ai.requirement_source import resolve_source_path
    try:
        path = binding['source_path']
        # Root-only shorthand has exactly one trusted scope. Neither text
        # controls nor generation_spec can supply an original item field.
        canonical_path = _canonical_binding_path(path, source)
        expected = resolve_source_path(source, canonical_path)
        value = binding.get('value', binding.get('original_value'))
        if _conflicting_binding_values(binding):
            raise ValueError('conflicting_binding_values')
        if type(value) is not type(expected) or value != expected:
            raise ValueError('binding_value_mismatch')
        if canonical_path != path or 'value' not in binding:
            protocol_assignments.append({'field': f'field_bindings[{index}]', 'source': 'protocol_adapter',
                                         'model_value': deepcopy(binding),
                                         'program_value': {'source_path': canonical_path, 'value': value}})
            binding['source_path'], binding['value'] = canonical_path, value
            binding.pop('original_value', None)
    except (ValueError, KeyError, TypeError):
        errors.append('field_binding')


def _validate_bindings(result: dict, source: dict, protocol_assignments: list, errors: list) -> list:
    """Check every root field binding and return the binding list to keep."""
    bindings = result.get('field_bindings', [])
    if not isinstance(bindings, list):
        errors.append('field_binding')
        bindings = []
    for index, binding in enumerate(bindings):
        _validate_binding(index, binding, source, protocol_assignments, errors)
    return bindings


def _quote_location(quote: Any, strings: list) -> tuple | None:
    """Find the first source string that contains the quote verbatim."""
    return next(((index, text.find(quote)) for index, text in enumerate(strings)
                 if isinstance(quote, str) and quote.strip() and quote in text), None)


def _validate_fact(fact: object, business_strings: list, strings: list,
                   ids: set, positions: list, errors: list) -> None:
    """One business fact must be quoted verbatim from the original source."""
    if (not isinstance(fact, dict) or not isinstance(fact.get('id'), str)
            or not fact['id'] or fact['id'] in ids):
        errors.append('fact_id')
        return
    ids.add(fact['id'])
    if fact.get('kind', 'business') != 'business':
        errors.append('source_fact_kind')
    quote = fact.get('quote')
    if not isinstance(quote, str) or not any(quote in text for text in business_strings):
        errors.append('business_fact_source')
    location = _quote_location(quote, strings)
    if location is None or not isinstance(quote, str):
        errors.append('source_quote')
        return
    positions.append({'id': fact['id'], 'quote': quote, 'source_string_index': location[0],
                      'start': location[1], 'end': location[1] + len(quote)})


def _validate_facts(facts: list, business_strings: list, strings: list,
                    errors: list) -> tuple:
    """Check fact IDs, kinds, business anchoring and source positions."""
    ids = set()
    positions = []
    for fact in facts:
        _validate_fact(fact, business_strings, strings, ids, positions, errors)
    return ids, positions


def _needs_alternate_criteria(suggestions: dict, alternate: object) -> bool:
    """A sibling key carries the same list when the canonical field is absent."""
    return (
        suggestions.get('acceptance_criteria') is None
        and isinstance(alternate, dict)
        and isinstance(alternate.get('criteria'), list)
        and suggestions.get('criteria') is None
    )


def _adapt_refine_suggestions(result: dict, kind: str, protocol_assignments: list) -> None:
    """Adapt alternate refinement spellings without changing any text."""
    if kind != 'refine' or not isinstance(result.get('suggestions'), dict):
        return
    suggestions = result['suggestions']
    if _needs_alternate_criteria(suggestions, result.get('suggestions_acceptance_criteria')):
        suggestions['acceptance_criteria'] = result.pop('suggestions_acceptance_criteria')
        suggestions.pop('criteria', None)
        protocol_assignments.append({'field': 'suggestions.acceptance_criteria', 'source': 'protocol_adapter',
                                     'model_path': 'suggestions_acceptance_criteria'})
    if 'acceptance_criteria' not in suggestions and isinstance(suggestions.get('criteria'), list):
        # An unambiguous canonical list can be adapted without changing text,
        # certainty or references. The raw candidate remains diagnostic evidence.
        suggestions['acceptance_criteria'] = {'criteria': suggestions.pop('criteria'),
                                              'reason': '结构适配：逐条依据见criteria'}
        protocol_assignments.append({'field': 'suggestions.acceptance_criteria', 'source': 'protocol_adapter',
                                     'model_path': 'suggestions.criteria'})


def _candidate_rows(result: dict, kind: str) -> list:
    """Refine suggestions form one row group; create and split carry row lists."""
    if kind != 'refine':
        rows = result.get('requirements' if kind == 'create' else 'items')
    else:
        rows = [result.get('suggestions', {}).get('acceptance_criteria')]
    if not isinstance(rows, list) or not rows or len(rows) > (20 if kind == 'create' else 50):
        raise RequirementGenerationError(['candidate_count'])
    return rows


def _explicit_units_present(kind: str, spec: Any) -> bool:
    """Only a create request with explicit numbered units binds rows to units."""
    return kind == 'create' and isinstance(spec, dict) and len(spec['source_units']) > 1


def _fact_matches_unit(owner: object, quote: object, units: dict, spec: Any) -> bool:
    """A fact must quote its declared unit, or the shared context."""
    origin = units.get(owner, {}).get('text') if isinstance(owner, str) else None
    if owner == 'shared':
        return isinstance(quote, str) and any(quote in text for text in spec['shared_context'])
    return isinstance(quote, str) and isinstance(origin, str) and quote in origin


def _fact_owners(facts: list, units: dict, spec: Any, errors: list) -> dict:
    """Map each fact to the request unit whose text quotes it."""
    owners = {}
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        owner, quote = fact.get('source_unit_id'), fact.get('quote')
        if not _fact_matches_unit(owner, quote, units, spec):
            errors.append('source_unit_fact')
        if isinstance(fact.get('id'), str):
            owners[fact['id']] = owner
    return owners


def _validate_row_units(rows: list, units: dict, errors: list) -> None:
    """Every request unit must own exactly one candidate row."""
    row_units = [row.get('source_unit_id') if isinstance(row, dict) else None for row in rows]
    if len(row_units) != len(units) or set(u for u in row_units if isinstance(u, str)) != set(units):
        errors.append('source_unit_assignment')


def _row_unit(row: dict, units: dict) -> Any:
    """Resolve the unit a row declares, when it declares a usable one."""
    unit_id = row.get('source_unit_id')
    return units.get(unit_id) if isinstance(unit_id, str) else None


def _validate_unit_criteria(criteria: object, unit: Any, owners: dict, errors: list) -> None:
    """Criteria may cite only their own unit's facts or the shared context."""
    if not isinstance(criteria, list):
        return
    for criterion in criteria:
        if isinstance(criterion, dict) and isinstance(criterion.get('fact_ids'), list):
            if any(isinstance(ref, str) and owners.get(ref) not in {unit['id'], 'shared'}
                   for ref in criterion['fact_ids']):
                errors.append('source_unit_reference')


def _validate_row_unit_fields(row: object, units: dict, owners: dict, errors: list) -> None:
    """A row must keep its unit's explicit fields and unit-local references."""
    if not isinstance(row, dict):
        return
    unit = _row_unit(row, units)
    if not unit:
        return
    if any(row.get(field_name) != value for field_name, value in unit['fields'].items()):
        errors.append('source_unit_fields')
    _validate_unit_criteria(row.get('criteria'), unit, owners, errors)


def _validate_source_units(rows: list, facts: list, spec: Any, errors: list) -> None:
    """Explicit numbered requests bind every row and fact to one source unit."""
    units = {u['id']: u for u in spec['source_units']}
    if len(rows) != len(units):
        errors.append('explicit_candidate_count')
    _validate_row_units(rows, units, errors)
    owners = _fact_owners(facts, units, spec, errors)
    for row in rows:
        _validate_row_unit_fields(row, units, owners, errors)


def _criteria_shape_invalid(criteria: object) -> bool:
    """A row must carry a bounded, non-empty criterion list."""
    return not isinstance(criteria, list) or not criteria or len(criteria) > 100


def _criterion_error(criterion: dict, ids: set) -> str | None:
    """Name the shape error of one criterion, if it has one."""
    text, refs = criterion.get('text'), criterion.get('fact_ids')
    if (not isinstance(text, str) or not text.strip()
            or not isinstance(refs, list)
            or any(not isinstance(ref, str) or ref not in ids for ref in refs)):
        return 'criterion_reference'
    if (criterion.get('certainty') not in {'fact', 'assumption', 'question'}
            or not isinstance(criterion.get('reason'), str)):
        return 'criterion_certainty'
    return None


def _rule_without_reference(rule_shaped: bool, refs: list) -> bool:
    """A rule statement that cites no fact cannot be adopted."""
    return rule_shaped and not refs


def _rule_unsupported(normalized_text: str, rule_shaped: bool, refs: list, quote_by_id: dict) -> bool:
    """A cited rule statement must stay covered by its quotes without a polarity flip."""
    if not rule_shaped or len(normalized_text) < _MIN_RULE_CHECK_LEN:
        return False
    cited_quotes = [_rule_normalized(quote_by_id[ref]) for ref in refs if ref in quote_by_id]
    if not cited_quotes:
        return False
    return _masked_coverage(normalized_text, cited_quotes) < _MIN_RULE_COVERAGE or \
        _polarity_flip(normalized_text, cited_quotes)


def _project_criterion(criterion: object, ctx: _ProtocolContext,
                       projection: _RowProjection, errors: list) -> None:
    """Project one model criterion, demoting unsupported rule statements."""
    if not isinstance(criterion, dict):
        errors.append('criterion_shape')
        return
    error = _criterion_error(criterion, ctx.ids)
    if error is not None:
        errors.append(error)
        return
    if criterion['certainty'] != 'fact':
        projection.pending.append(criterion)
        return
    text, refs = criterion['text'], criterion['fact_ids']
    # R4-S01~S03: a fact-marked rule statement must stay anchored in the text it
    # cites. Restrictive rules (prohibition/exception/scope) whose wording extends
    # or flips beyond the cited quotes are demoted to pending questions instead of
    # becoming adoptable acceptance criteria.
    normalized_text = _rule_normalized(text)
    rule_shaped = bool(_RULE_MARKER.search(normalized_text))
    if _rule_without_reference(rule_shaped, refs):
        projection.pending.append({**criterion, 'certainty': 'question', 'pending_reason': 'rule_without_source'})
        ctx.rule_checks['downgraded'] += 1
        return
    if not refs:
        errors.append('fact_without_reference')
        return
    if _rule_unsupported(normalized_text, rule_shaped, refs, ctx.quote_by_id):
        projection.pending.append({**criterion, 'certainty': 'question', 'pending_reason': 'rule_without_source'})
        ctx.covered.update(refs)
        ctx.rule_checks['downgraded'] += 1
        return
    projection.mappings.append({'index': len(projection.texts), 'fact_ids': refs, 'certainty': 'fact',
                                'reason': criterion['reason'], 'review_status': 'model_claim'})
    projection.texts.append(text.strip())
    ctx.covered.update(refs)


def _project_cited_rules(projection: _RowProjection, ctx: _ProtocolContext,
                         protocol_assignments: list) -> None:
    """Project a cited rule quote verbatim when no criterion expresses it."""
    # R4-S01: a cited rule fact must actually be expressed by the criteria
    # that adopt it. When a permission/exception quote is cited but its
    # content is missing from the adopted text, project the original wording
    # verbatim so the source rule enters the acceptable criteria.
    cited_rule_refs = {ref for mapping in projection.mappings for ref in mapping['fact_ids']}
    cited_rule_refs |= {ref for entry in projection.pending
                        if isinstance(entry, dict) and entry.get('pending_reason') == 'rule_without_source'
                        for ref in (entry.get('fact_ids') or []) if isinstance(ref, str)}
    for ref in sorted(cited_rule_refs):
        quote = ctx.quote_by_id.get(ref, '')
        normalized_quote = _rule_normalized(quote)
        if not normalized_quote or not _rule_statement(normalized_quote):
            continue
        if any(_masked_coverage(normalized_quote, [_rule_normalized(own_text)]) >= 0.6
               for own_text in projection.texts):
            continue
        projection.texts.append(quote)
        projection.mappings.append({'index': len(projection.texts) - 1, 'fact_ids': [ref], 'certainty': 'fact',
                                    'reason': '所引原文规则语句未被既有标准表达，按原文补录',
                                    'review_status': 'protocol_projected'})
        ctx.covered.add(ref)
        ctx.rule_checks['projected'] += 1
        protocol_assignments.append({'field': f'acceptance_criteria[{len(projection.texts) - 1}]',
                                     'source': 'protocol_rule_projection',
                                     'program_value': {'quote': quote, 'fact_ids': [ref]}})


def _project_row(row: object, ctx: _ProtocolContext, errors: list,
                 protocol_assignments: list) -> None:
    """Turn one candidate row's criteria into adoptable text plus provenance."""
    if not isinstance(row, dict):
        errors.append('candidate_shape')
        return
    if 'field_bindings' in row:
        # Bindings are root-only: never preserve an unverified nested metadata claim.
        errors.append('field_binding_location')
    criteria = row.pop('criteria', None)
    if _criteria_shape_invalid(criteria):
        errors.append('criteria_shape')
        return
    projection = _RowProjection()
    for criterion in criteria:
        _project_criterion(criterion, ctx, projection, errors)
    _project_cited_rules(projection, ctx, protocol_assignments)
    if not projection.texts:
        errors.append('no_confirmed_criteria')
    row['provenance'] = {'version': 2, 'source_facts': ctx.positions, 'criteria': projection.mappings,
                         'pending_criteria': projection.pending, 'review_status': 'model_claim',
                         'rule_checks': dict(ctx.rule_checks),
                         'semantic_entailment': 'requires_human_review'}
    if ctx.kind == 'refine':
        row.update(value='\n'.join(projection.texts), certainty='fact')
    else:
        row['acceptance_criteria'] = '\n'.join(projection.texts) if ctx.kind == 'create' else projection.texts


def _protocol_generation(positions: list, protocol_assignments: list, spec: Any, bindings: list) -> dict:
    """Record what the protocol adjusted so the raw candidate stays auditable."""
    return {'protocol_version': 2, 'source_facts': positions,
            'validation': 'traceability_only', 'content_calls': 1,
            'protocol_assignments': protocol_assignments,
            'protocol_revision': spec['revision'] if spec else 2, 'field_bindings': bindings}


def project_protocol(output: dict, source: dict, kind: str) -> dict:
    """Validate traceability and adapt to existing fields, without judging entailment.

    Canonical model criteria are consumed once. The projected ordinary field owns
    approved text; metadata stores indices/refs only. Unconfirmed text stays in
    pending_criteria and is never silently included in an adoptable field.
    """
    errors = []
    if not isinstance(output, dict) or output.get('protocol_version') != 2:
        raise RequirementGenerationError(['protocol_version'])
    result = deepcopy(output)
    protocol_assignments = []
    # Local fact IDs belong to their row. Namespace them when lifting to the
    # protocol root, preserving quotations and only rewriting that row's refs.
    _lift_row_facts(result, kind, protocol_assignments)
    facts = _require_facts(result)
    quote_by_id = _quote_index(facts)
    rule_checks = {'downgraded': 0, 'projected': 0}
    spec = source.get('generation_spec')
    strings = source_strings({key: value for key, value in source.items() if key != 'generation_spec'})
    business_strings = spec['business_sources'] if isinstance(spec, dict) else strings
    bindings = _validate_bindings(result, source, protocol_assignments, errors)
    ids, positions = _validate_facts(facts, business_strings, strings, errors)
    _adapt_refine_suggestions(result, kind, protocol_assignments)
    rows = _candidate_rows(result, kind)
    if _explicit_units_present(kind, spec):
        _validate_source_units(rows, facts, spec, errors)
    covered: set = set()
    ctx = _ProtocolContext(
        kind=kind, spec=spec, quote_by_id=quote_by_id, ids=ids,
        rule_checks=rule_checks, covered=covered, positions=positions,
    )
    for row in rows:
        _project_row(row, ctx, errors, protocol_assignments)
    if ids - covered:
        errors.append('unmapped_source_facts')
    if errors:
        raise RequirementGenerationError(sorted(set(errors)))
    result['_generation'] = _protocol_generation(positions, protocol_assignments, spec, bindings)
    return result


def invalidate_provenance(payload: dict) -> dict:
    """Human edits cannot inherit a model's claim of source support."""
    result = deepcopy(payload)
    for row in ([result] + list(result.get('suggestions', {}).values()) + result.get('items', [])):
        if isinstance(row, dict) and isinstance(row.get('provenance'), dict):
            row['provenance']['review_status'] = 'human_edited'
            for mapping in row['provenance'].get('criteria', []):
                mapping['review_status'] = 'human_edited'
    if 'generation' in result:
        result['generation']['review_status'] = 'human_edited'
    return result


_REFINEMENT_FIELDS = frozenset({
    'title', 'description', 'acceptance_criteria', 'risk', 'execution_constraints',
    'clarification_questions',
})


def _split_dependency_error(rows: list) -> bool:
    """Dependencies must point at another row inside the same candidate."""
    ids = {row.id for row in rows}
    return (
        len(ids) != len(rows)
        or any(dep == row.id or dep not in ids for row in rows for dep in row.depends_on)
    )


def _validate_split_candidate(output: dict, source: dict) -> None:
    """Split rows must match the decomposition schema, hierarchy and dependencies."""
    from pydantic import ValidationError
    from app.ai.drafts.schemas import DecompositionReviewUpdate
    from app.work_items.ai_requirement_drafts import _has_dependency_cycle

    try:
        rows = DecompositionReviewUpdate.model_validate(
            {'expected_revision': 1, 'items': output.get('items')}
        ).items
    except ValidationError as exc:
        raise RequirementGenerationError(['candidate_schema']) from exc
    allowed = allowed_direct_child_types(source['work_item']['type'])
    if any(row.type.value not in allowed for row in rows):
        raise RequirementGenerationError(['child_hierarchy'])
    if _split_dependency_error(rows) or _has_dependency_cycle(
        [row.model_dump(mode='json') for row in rows]
    ):
        raise RequirementGenerationError(['dependencies'])


def _validate_refine_candidate(output: dict) -> None:
    """Refinement suggestions must span known fields with scalar values."""
    from pydantic import ValidationError
    from app.ai.drafts.schemas import RequirementRefinementUpdate

    try:
        request = RequirementRefinementUpdate.model_validate({
            'expected_revision': 1,
            'suggestions': output.get('suggestions'),
            'clarification_questions': output.get('clarification_questions', []),
        })
    except ValidationError as exc:
        raise RequirementGenerationError(['candidate_schema']) from exc
    if not request.suggestions or set(request.suggestions) - _REFINEMENT_FIELDS:
        raise RequirementGenerationError(['refinement_fields'])
    if any(
        not isinstance(value.value, (str, type(None)))
        for field_name, value in request.suggestions.items()
        if field_name != 'clarification_questions'
    ):
        raise RequirementGenerationError(['candidate_schema'])


def _create_row_invalid(row: dict, types: set, priorities: set) -> bool:
    """One created requirement row must carry the complete adoptable shape."""
    if not isinstance(row.get('title'), str) or not row['title'].strip():
        return True
    if not isinstance(row.get('description'), str):
        return True
    if row.get('type') not in types or row.get('priority') not in priorities:
        return True
    questions = row.get('clarification_questions', [])
    if not isinstance(questions, list):
        return True
    return any(not isinstance(question, str) for question in questions)


def _validate_create_rows(rows: list) -> None:
    """Reject rows that a reviewer or the writer could not adopt."""
    from app.models.work_item import WorkItemPriority, WorkItemType

    types = {t.value for t in WorkItemType}
    priorities = {p.value for p in WorkItemPriority}
    if any(_create_row_invalid(row, types, priorities) for row in rows):
        raise RequirementGenerationError(['candidate_schema'])


def _validate_explicit_create(source_text: str, rows: list) -> None:
    """Explicit request syntax constrains counts and fields; it never splits text."""
    if '请创建一条事项' in source_text:
        if len(rows) != 1:
            raise RequirementGenerationError(['explicit_candidate_count'])
        for field_name, pattern in (('type', r'类别明确为\s*(\w+)'), ('priority', r'优先级明确为\s*(\w+)')):
            match = re.search(pattern, source_text)
            if match and rows[0].get(field_name) != match.group(1):
                raise RequirementGenerationError(['explicit_candidate_fields'])
    if '每项各建一条事项' in source_text:
        numbered = re.findall(r'(?:^|[。；;]\s*)(\d+)\.\s*', source_text)
        if numbered and numbered == [str(i) for i in range(1, len(numbered) + 1)] and len(rows) != len(numbered):
            raise RequirementGenerationError(['explicit_candidate_count'])


def _validate_create_candidate(output: dict, source: dict) -> None:
    """Create rows must satisfy the explicit request syntax and the row shape."""
    rows = output.get('requirements', [])
    # Explicit request syntax is a deterministic count constraint, not an
    # inferred split of the business text. Never silently drop extra rows.
    _validate_explicit_create(source.get('raw_text', ''), rows)
    _validate_create_rows(rows)


def validate_candidate(output: dict, kind: str, source: dict) -> None:
    """Validate actual projected candidates before persistence or content repair."""
    if kind == 'split':
        _validate_split_candidate(output, source)
    elif kind == 'refine':
        _validate_refine_candidate(output)
    else:
        _validate_create_candidate(output, source)


def _schema_question_diagnostics(code: str, candidate: dict, rows: list, kind: str) -> list:
    """Point at the concrete question field that broke the schema."""
    question_groups = [('clarification_questions', candidate.get('clarification_questions', []))]
    if kind == 'create':
        question_groups += [
            (f'requirements[{i}].clarification_questions', row.get('clarification_questions', []))
            for i, row in enumerate(rows) if isinstance(row, dict)
        ]
    bad_questions = []
    for path, questions in question_groups:
        if not isinstance(questions, list):
            bad_questions.append({'code': code, 'path': path, 'expected': 'list of strings',
                                  'actual': questions})
        else:
            bad_questions += [
                {'code': code, 'path': f'{path}[{i}]', 'expected': 'string question', 'actual': question}
                for i, question in enumerate(questions) if not isinstance(question, str)
            ]
    return bad_questions


def _binding_diagnostics(code: str, candidate: dict, source: dict, spec: dict) -> list | None:
    """Explain every root binding that does not match the original field."""
    from app.ai.requirement_source import resolve_source_path
    bindings = candidate.get('field_bindings')
    if not isinstance(bindings, list):
        return None
    diagnostics = []
    for index, binding in enumerate(bindings):
        try:
            value = resolve_source_path(source, binding['source_path'])
            if type(binding.get('value')) is type(value) and binding['value'] == value:
                continue
            expected_binding = {'source_path': binding['source_path'], 'value': value}
        except (ValueError, KeyError, TypeError):
            expected_binding = {'allowed_original_fields': spec.get('field_metadata', {}),
                                'instruction': 'omit binding if no original work_item field exists'}
        diagnostics.append({'code': code, 'path': f'field_bindings[{index}]',
                            'expected': expected_binding, 'actual': binding})
    return diagnostics


def _nested_binding_diagnostics(code: str, rows: list, key: str) -> list:
    """Nested bindings are never preserved; list every offending row."""
    diagnostics = []
    for index, row in enumerate(rows):
        if isinstance(row, dict) and 'field_bindings' in row:
            diagnostics.append({'code': code, 'path': f'{key}[{index}].field_bindings',
                                'expected': 'no nested bindings; root bindings must match original work_item fields',
                                'actual': row['field_bindings']})
    return diagnostics


def _source_unit_field_diagnostics(code: str, rows: list, spec: dict, key: str) -> list:
    """Compare each row with the explicit fields of its declared source unit."""
    units = {u['id']: u for u in spec.get('source_units', [])}
    diagnostics = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get('source_unit_id'), str):
            continue
        for field_name, value in units.get(row['source_unit_id'], {}).get('fields', {}).items():
            if row.get(field_name) != value:
                diagnostics.append({'code': code, 'path': f'{key}[{index}].{field_name}',
                                    'expected': value, 'actual': row.get(field_name)})
    return diagnostics


def _unmapped_fact_diagnostics(code: str, rows: list, facts: list) -> list:
    """List the business facts that no adopted fact-criterion references."""
    covered = {ref for row in rows if isinstance(row, dict)
               for criterion in (row['criteria'] if isinstance(row.get('criteria'), list) else [])
               if isinstance(criterion, dict) and criterion.get('certainty') == 'fact'
               for ref in (criterion['fact_ids'] if isinstance(criterion.get('fact_ids'), list) else [])
               if isinstance(ref, str)}
    diagnostics = []
    for index, fact in enumerate(facts):
        if isinstance(fact, dict) and fact.get('id') not in covered:
            diagnostics.append({'code': code, 'path': f'source_facts[{index}].id',
                                'expected': 'at least one fact criterion referencing this business fact',
                                'actual': fact.get('id')})
    return diagnostics


def _quote_diagnostics(code: str, source: dict, spec: dict, facts: list) -> list:
    """Show the literal source strings a cited quote must appear in."""
    originals = source_strings({k: v for k, v in source.items() if k != 'generation_spec'})
    business = spec.get('business_sources', originals)
    diagnostics = []
    for index, fact in enumerate(facts):
        quote = fact.get('quote') if isinstance(fact, dict) else None
        texts = originals if code == 'source_quote' else business
        if not isinstance(quote, str) or not any(quote in text for text in texts):
            diagnostics.append({'code': code, 'path': f'source_facts[{index}].quote', 'actual': quote,
                                'expected': 'literal business quote' if code == 'business_fact_source'
                                else 'literal original source quote'})
    return diagnostics


def _generic_diagnostic(code: str, rows: list, key: str, expected: object) -> dict:
    """Fallback feedback: where to look and what was expected."""
    return {
        'code': code,
        'path': key if code.startswith(('explicit_candidate', 'source_unit')) else 'source_facts',
        'expected': expected,
        'actual': len(rows) if code == 'explicit_candidate_count' else None,
    }


def _quote_or_generic_diagnostics(code: str, source: dict, spec: dict, facts: list,
                                  rows: list, key: str, expected: object) -> list:
    """Quote problems list offending facts; anything else gets one summary entry."""
    if code in {'source_quote', 'business_fact_source'}:
        return _quote_diagnostics(code, source, spec, facts)
    return [_generic_diagnostic(code, rows, key, expected)]


def _repair_diagnostics_for(code: str, *, candidate: dict, rows: list, facts: list,
                            source: dict, spec: dict, key: str, kind: str) -> list:
    """Explain one repair code with its expected value and the observed one."""
    expected = {
        'explicit_candidate_count': spec.get('required_count'),
        'source_unit_assignment': [u['id'] for u in spec.get('source_units', [])],
        'source_unit_fields': [{u['id']: u['fields']} for u in spec.get('source_units', [])],
        'source_unit_reference': 'only this source_unit_id or shared facts',
        'source_unit_fact': 'quote must belong to its declared source unit',
        'business_fact_source': 'literal business_sources quote; controls belong to fields, not criteria',
        'source_fact_kind': 'source_facts contains business only; verified metadata goes in field_bindings',
        'field_binding': 'original work_item scalar at source_path, same type and value',
        'field_binding_location': 'field_bindings is root-only, with verified original work_item paths',
        'candidate_schema': 'questions are strings; candidate fields match this operation schema',
    }.get(code, 'complete valid structure and source-bound business criteria')
    if code == 'candidate_schema':
        bad_questions = _schema_question_diagnostics(code, candidate, rows, kind)
        if bad_questions:
            return bad_questions
    elif code == 'field_binding':
        binding_diagnostics = _binding_diagnostics(code, candidate, source, spec)
        if binding_diagnostics is not None:
            return binding_diagnostics
    elif code == 'field_binding_location':
        return _nested_binding_diagnostics(code, rows, key)
    elif code == 'source_unit_fields':
        return _source_unit_field_diagnostics(code, rows, spec, key)
    elif code == 'unmapped_source_facts':
        return _unmapped_fact_diagnostics(code, rows, facts)
    return _quote_or_generic_diagnostics(code, source, spec, facts, rows, key, expected)


def repair_diagnostics(codes: list[str], candidate: dict, source: dict, kind: str) -> list[dict]:
    """Actionable expected/actual feedback; never uses lexical semantic guesses."""
    candidate = candidate if isinstance(candidate, dict) else {}
    facts = candidate.get('source_facts', [])
    facts = facts if isinstance(facts, list) else []
    key = 'requirements' if kind == 'create' else ('items' if kind == 'split' else 'suggestions.acceptance_criteria')
    suggestions = candidate.get('suggestions')
    rows = candidate.get(key, []) if kind != 'refine' else [suggestions.get('acceptance_criteria') if isinstance(suggestions, dict) else None]
    rows = rows if isinstance(rows, list) else []
    spec = source.get('generation_spec', {})
    diagnostics = []
    for code in codes:
        diagnostics.extend(_repair_diagnostics_for(
            code, candidate=candidate, rows=rows, facts=facts,
            source=source, spec=spec, key=key, kind=kind,
        ))
    return diagnostics
