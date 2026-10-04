"""Shared requirement candidate construction; formal adoption stays in its writer."""
from __future__ import annotations

from copy import deepcopy
import re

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
    if 'source_facts' not in result and kind in {'create', 'split'}:
        local_rows = result.get('requirements' if kind == 'create' else 'items')
        if isinstance(local_rows, list) and local_rows and all(isinstance(r, dict) and isinstance(r.get('source_facts'), list) and r['source_facts'] for r in local_rows):
            lifted = []
            for index, row in enumerate(local_rows):
                local_facts = row.pop('source_facts')
                local_ids = [f.get('id') for f in local_facts if isinstance(f, dict)]
                if len(local_ids) != len(local_facts) or any(not isinstance(i, str) or not i for i in local_ids) or len(set(local_ids)) != len(local_ids):
                    raise RequirementGenerationError(['fact_id'])
                mapping = {i: f'row{index + 1}:{i}' for i in local_ids}
                lifted.extend({**f, 'id': mapping[f['id']]} for f in local_facts)
                local_criteria = row.get('criteria')
                for criterion in local_criteria if isinstance(local_criteria, list) else []:
                    if isinstance(criterion, dict) and isinstance(criterion.get('fact_ids'), list):
                        if any(not isinstance(ref, str) or ref not in mapping for ref in criterion['fact_ids']):
                            raise RequirementGenerationError(['criterion_reference'])
                        criterion['fact_ids'] = [mapping[ref] for ref in criterion['fact_ids']]
            result['source_facts'] = lifted
            protocol_assignments.append({'field': 'source_facts', 'source': 'protocol_adapter', 'model_path': 'rows.source_facts', 'id_scope': 'per_row'})
    facts = result.get('source_facts')
    if not isinstance(facts, list) or not facts or len(facts) > 100:
        raise RequirementGenerationError(['source_facts'])
    quote_by_id = {fact['id']: fact['quote'] for fact in facts
                   if isinstance(fact, dict) and isinstance(fact.get('id'), str) and isinstance(fact.get('quote'), str)}
    rule_checks = {'downgraded': 0, 'projected': 0}
    spec = source.get('generation_spec')
    strings = source_strings({key: value for key, value in source.items() if key != 'generation_spec'})
    business_strings = spec['business_sources'] if isinstance(spec, dict) else strings
    bindings = result.get('field_bindings', [])
    from app.ai.requirement_source import resolve_source_path
    if not isinstance(bindings, list):
        errors.append('field_binding')
        bindings = []
    for index, binding in enumerate(bindings):
        try:
            path = binding['source_path']
            # Root-only shorthand has exactly one trusted scope. Neither text
            # controls nor generation_spec can supply an original item field.
            canonical_path = f'work_item.{path}' if path in {'id', 'type', 'priority', 'revision'} and path not in source else path
            expected = resolve_source_path(source, canonical_path)
            value = binding.get('value', binding.get('original_value'))
            if 'value' in binding and 'original_value' in binding and (
                    type(binding['value']) is not type(binding['original_value']) or binding['value'] != binding['original_value']):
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
    ids = set()
    positions = []
    for fact in facts:
        if not isinstance(fact, dict) or not isinstance(fact.get('id'), str) or not fact['id'] or fact['id'] in ids:
            errors.append('fact_id')
            continue
        ids.add(fact['id'])
        if fact.get('kind', 'business') != 'business':
            errors.append('source_fact_kind')
        quote = fact.get('quote')
        if not isinstance(quote, str) or not any(quote in text for text in business_strings):
            errors.append('business_fact_source')
        location = next(((index, text.find(quote)) for index, text in enumerate(strings)
                         if isinstance(quote, str) and quote.strip() and quote in text), None)
        if location is None or not isinstance(quote, str):
            errors.append('source_quote')
        else:
            positions.append({'id': fact['id'], 'quote': quote, 'source_string_index': location[0],
                              'start': location[1], 'end': location[1] + len(quote)})
    if kind == 'refine' and isinstance(result.get('suggestions'), dict):
        suggestions = result['suggestions']
        alternate = result.get('suggestions_acceptance_criteria')
        if suggestions.get('acceptance_criteria') is None and isinstance(alternate, dict) and isinstance(alternate.get('criteria'), list) and suggestions.get('criteria') is None:
            suggestions['acceptance_criteria'] = result.pop('suggestions_acceptance_criteria')
            suggestions.pop('criteria', None)
            protocol_assignments.append({'field': 'suggestions.acceptance_criteria', 'source': 'protocol_adapter', 'model_path': 'suggestions_acceptance_criteria'})
        if 'acceptance_criteria' not in suggestions and isinstance(suggestions.get('criteria'), list):
            # An unambiguous canonical list can be adapted without changing text,
            # certainty or references. The raw candidate remains diagnostic evidence.
            suggestions['acceptance_criteria'] = {'criteria': suggestions.pop('criteria'), 'reason': '结构适配：逐条依据见criteria'}
            protocol_assignments.append({'field': 'suggestions.acceptance_criteria', 'source': 'protocol_adapter', 'model_path': 'suggestions.criteria'})
    if kind == 'refine':
        rows = [result.get('suggestions', {}).get('acceptance_criteria')]
    else:
        rows = result.get('requirements' if kind == 'create' else 'items')
    if not isinstance(rows, list) or not rows or len(rows) > (20 if kind == 'create' else 50):
        raise RequirementGenerationError(['candidate_count'])
    if kind == 'create' and isinstance(spec, dict) and len(spec['source_units']) > 1:
        units = {u['id']: u for u in spec['source_units']}
        if len(rows) != len(units):
            errors.append('explicit_candidate_count')
        row_units = [row.get('source_unit_id') if isinstance(row, dict) else None for row in rows]
        if len(row_units) != len(units) or set(u for u in row_units if isinstance(u, str)) != set(units):
            errors.append('source_unit_assignment')
        owners = {}
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            owner, quote = fact.get('source_unit_id'), fact.get('quote')
            origin = units.get(owner, {}).get('text') if isinstance(owner, str) else None
            if owner == 'shared':
                valid_owner = isinstance(quote, str) and any(quote in text for text in spec['shared_context'])
            else:
                valid_owner = isinstance(quote, str) and isinstance(origin, str) and quote in origin
            if not valid_owner:
                errors.append('source_unit_fact')
            if isinstance(fact.get('id'), str):
                owners[fact['id']] = owner
        for row in rows:
            if not isinstance(row, dict):
                continue
            unit = units.get(row.get('source_unit_id')) if isinstance(row.get('source_unit_id'), str) else None
            if unit:
                if any(row.get(field) != value for field, value in unit['fields'].items()):
                    errors.append('source_unit_fields')
                criteria = row.get('criteria')
                if isinstance(criteria, list):
                    for criterion in criteria:
                        if isinstance(criterion, dict) and isinstance(criterion.get('fact_ids'), list):
                            if any(isinstance(ref, str) and owners.get(ref) not in {unit['id'], 'shared'} for ref in criterion['fact_ids']):
                                errors.append('source_unit_reference')
    covered = set()
    for row in rows:
        if not isinstance(row, dict):
            errors.append('candidate_shape')
            continue
        if 'field_bindings' in row:
            # Bindings are root-only: never preserve an unverified nested metadata claim.
            errors.append('field_binding_location')
        criteria = row.pop('criteria', None)
        if not isinstance(criteria, list) or not criteria or len(criteria) > 100:
            errors.append('criteria_shape')
            continue
        texts, mappings, pending = [], [], []
        for criterion in criteria:
            if not isinstance(criterion, dict):
                errors.append('criterion_shape')
                continue
            text, refs, certainty = criterion.get('text'), criterion.get('fact_ids'), criterion.get('certainty')
            if not isinstance(text, str) or not text.strip() or not isinstance(refs, list) or any(not isinstance(ref, str) or ref not in ids for ref in refs):
                errors.append('criterion_reference')
                continue
            if certainty not in {'fact', 'assumption', 'question'} or not isinstance(criterion.get('reason'), str):
                errors.append('criterion_certainty')
                continue
            if certainty != 'fact':
                pending.append(criterion)
                continue
            # R4-S01~S03: a fact-marked rule statement must stay anchored in the
            # text it cites. Restrictive rules (prohibition/exception/scope) whose
            # wording extends or flips beyond the cited quotes are demoted to
            # pending questions instead of becoming adoptable acceptance criteria.
            normalized_text = _rule_normalized(text)
            rule_shaped = bool(_RULE_MARKER.search(normalized_text))
            if rule_shaped and not refs:
                pending.append({**criterion, 'certainty': 'question', 'pending_reason': 'rule_without_source'})
                rule_checks['downgraded'] += 1
                continue
            if not refs:
                errors.append('fact_without_reference')
                continue
            cited_quotes = [_rule_normalized(quote_by_id[ref]) for ref in refs if ref in quote_by_id]
            if rule_shaped and len(normalized_text) >= _MIN_RULE_CHECK_LEN and cited_quotes:
                unsupported = _masked_coverage(normalized_text, cited_quotes) < _MIN_RULE_COVERAGE or \
                    _polarity_flip(normalized_text, cited_quotes)
                if unsupported:
                    pending.append({**criterion, 'certainty': 'question', 'pending_reason': 'rule_without_source'})
                    covered.update(refs)
                    rule_checks['downgraded'] += 1
                    continue
            mappings.append({'index': len(texts), 'fact_ids': refs, 'certainty': certainty,
                             'reason': criterion['reason'], 'review_status': 'model_claim'})
            texts.append(text.strip())
            covered.update(refs)
        # R4-S01: a cited rule fact must actually be expressed by the criteria
        # that adopt it. When a permission/exception quote is cited but its
        # content is missing from the adopted text, project the original wording
        # verbatim so the source rule enters the acceptable criteria.
        cited_rule_refs = {ref for mapping in mappings for ref in mapping['fact_ids']}
        cited_rule_refs |= {ref for entry in pending
                            if isinstance(entry, dict) and entry.get('pending_reason') == 'rule_without_source'
                            for ref in (entry.get('fact_ids') or []) if isinstance(ref, str)}
        for ref in sorted(cited_rule_refs):
            quote = quote_by_id.get(ref, '')
            normalized_quote = _rule_normalized(quote)
            if not normalized_quote or not _rule_statement(normalized_quote):
                continue
            if any(_masked_coverage(normalized_quote, [_rule_normalized(own_text)]) >= 0.6 for own_text in texts):
                continue
            texts.append(quote)
            mappings.append({'index': len(texts) - 1, 'fact_ids': [ref], 'certainty': 'fact',
                             'reason': '所引原文规则语句未被既有标准表达，按原文补录',
                             'review_status': 'protocol_projected'})
            covered.add(ref)
            rule_checks['projected'] += 1
            protocol_assignments.append({'field': f'acceptance_criteria[{len(texts) - 1}]', 'source': 'protocol_rule_projection',
                                         'program_value': {'quote': quote, 'fact_ids': [ref]}})
        if not texts:
            errors.append('no_confirmed_criteria')
        provenance = {'version': 2, 'source_facts': positions, 'criteria': mappings,
                      'pending_criteria': pending, 'review_status': 'model_claim',
                      'rule_checks': dict(rule_checks),
                      'semantic_entailment': 'requires_human_review'}
        row['provenance'] = provenance
        if kind == 'refine':
            row.update(value='\n'.join(texts), certainty='fact')
        else:
            row['acceptance_criteria'] = '\n'.join(texts) if kind == 'create' else texts
    if ids - covered:
        errors.append('unmapped_source_facts')
    if errors:
        raise RequirementGenerationError(sorted(set(errors)))
    result['_generation'] = {'protocol_version': 2, 'source_facts': positions,
                             'validation': 'traceability_only', 'content_calls': 1, 'protocol_assignments': protocol_assignments,
                             'protocol_revision': spec['revision'] if spec else 2, 'field_bindings': bindings}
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


def validate_candidate(output: dict, kind: str, source: dict) -> None:
    """Validate actual projected candidates before persistence or content repair."""
    from pydantic import ValidationError
    from app.ai.drafts.schemas import DecompositionReviewUpdate, RequirementRefinementUpdate
    from app.models.work_item import WorkItemPriority, WorkItemType
    if kind == 'split':
        try:
            rows = DecompositionReviewUpdate.model_validate({'expected_revision': 1, 'items': output.get('items')}).items
        except ValidationError as exc:
            raise RequirementGenerationError(['candidate_schema']) from exc
        allowed = allowed_direct_child_types(source['work_item']['type'])
        if any(row.type.value not in allowed for row in rows):
            raise RequirementGenerationError(['child_hierarchy'])
        from app.work_items.ai_requirement_drafts import _has_dependency_cycle
        ids = {row.id for row in rows}
        if len(ids) != len(rows) or any(dep == row.id or dep not in ids for row in rows for dep in row.depends_on) or _has_dependency_cycle([row.model_dump(mode='json') for row in rows]):
            raise RequirementGenerationError(['dependencies'])
    elif kind == 'refine':
        try:
            request = RequirementRefinementUpdate.model_validate({'expected_revision': 1, 'suggestions': output.get('suggestions'), 'clarification_questions': output.get('clarification_questions', [])})
        except ValidationError as exc:
            raise RequirementGenerationError(['candidate_schema']) from exc
        if not request.suggestions or set(request.suggestions) - {'title', 'description', 'acceptance_criteria', 'risk', 'execution_constraints', 'clarification_questions'}:
            raise RequirementGenerationError(['refinement_fields'])
        if any(not isinstance(value.value, (str, type(None))) for field, value in request.suggestions.items() if field != 'clarification_questions'):
            raise RequirementGenerationError(['candidate_schema'])
    else:
        rows = output.get('requirements', [])
        # Explicit request syntax is a deterministic count constraint, not an
        # inferred split of the business text. Never silently drop extra rows.
        source_text = source.get('raw_text', '')
        if '请创建一条事项' in source_text:
            if len(rows) != 1:
                raise RequirementGenerationError(['explicit_candidate_count'])
            for field, pattern in (('type', r'类别明确为\s*(\w+)'), ('priority', r'优先级明确为\s*(\w+)')):
                match = re.search(pattern, source_text)
                if match and rows[0].get(field) != match.group(1):
                    raise RequirementGenerationError(['explicit_candidate_fields'])
        if '每项各建一条事项' in source_text:
            numbered = re.findall(r'(?:^|[。；;]\s*)(\d+)\.\s*', source_text)
            if numbered and numbered == [str(i) for i in range(1, len(numbered) + 1)] and len(rows) != len(numbered):
                raise RequirementGenerationError(['explicit_candidate_count'])
        if any(not isinstance(row.get('title'), str) or not row['title'].strip()
               or not isinstance(row.get('description'), str)
               or row.get('type') not in {t.value for t in WorkItemType}
               or row.get('priority') not in {p.value for p in WorkItemPriority}
               or not isinstance(row.get('clarification_questions', []), list)
               or any(not isinstance(question, str) for question in row.get('clarification_questions', []))
               for row in rows):
            raise RequirementGenerationError(['candidate_schema'])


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
            question_groups = [('clarification_questions', candidate.get('clarification_questions', []))]
            if kind == 'create':
                question_groups += [(f'requirements[{i}].clarification_questions', row.get('clarification_questions', []))
                                    for i, row in enumerate(rows) if isinstance(row, dict)]
            bad_questions = []
            for path, questions in question_groups:
                if not isinstance(questions, list):
                    bad_questions.append({'code': code, 'path': path, 'expected': 'list of strings', 'actual': questions})
                else:
                    bad_questions += [{'code': code, 'path': f'{path}[{i}]', 'expected': 'string question', 'actual': question}
                                      for i, question in enumerate(questions) if not isinstance(question, str)]
            if bad_questions:
                diagnostics.extend(bad_questions)
                continue
        if code == 'field_binding':
            from app.ai.requirement_source import resolve_source_path
            bindings = candidate.get('field_bindings')
            if isinstance(bindings, list):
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
                continue
        if code == 'field_binding_location':
            for index, row in enumerate(rows):
                if isinstance(row, dict) and 'field_bindings' in row:
                    diagnostics.append({'code': code, 'path': f'{key}[{index}].field_bindings',
                                        'expected': 'no nested bindings; root bindings must match original work_item fields',
                                        'actual': row['field_bindings']})
            continue
        if code == 'source_unit_fields':
            units = {u['id']: u for u in spec.get('source_units', [])}
            for index, row in enumerate(rows):
                if not isinstance(row, dict) or not isinstance(row.get('source_unit_id'), str):
                    continue
                for field, value in units.get(row['source_unit_id'], {}).get('fields', {}).items():
                    if row.get(field) != value:
                        diagnostics.append({'code': code, 'path': f'{key}[{index}].{field}',
                                            'expected': value, 'actual': row.get(field)})
            continue
        if code == 'unmapped_source_facts':
            covered = {ref for row in rows if isinstance(row, dict)
                       for criterion in (row['criteria'] if isinstance(row.get('criteria'), list) else []) if isinstance(criterion, dict)
                       and criterion.get('certainty') == 'fact'
                       for ref in (criterion['fact_ids'] if isinstance(criterion.get('fact_ids'), list) else []) if isinstance(ref, str)}
            for index, fact in enumerate(facts):
                if isinstance(fact, dict) and fact.get('id') not in covered:
                    diagnostics.append({'code': code, 'path': f'source_facts[{index}].id',
                                        'expected': 'at least one fact criterion referencing this business fact',
                                        'actual': fact.get('id')})
            continue
        if code in {'source_quote', 'business_fact_source'}:
            originals = source_strings({k: v for k, v in source.items() if k != 'generation_spec'})
            business = spec.get('business_sources', originals)
            for index, fact in enumerate(facts):
                quote = fact.get('quote') if isinstance(fact, dict) else None
                texts = originals if code == 'source_quote' else business
                if not isinstance(quote, str) or not any(quote in text for text in texts):
                    diagnostics.append({'code': code, 'path': f'source_facts[{index}].quote', 'actual': quote, 'expected': 'literal business quote' if code == 'business_fact_source' else 'literal original source quote'})
        else:
            diagnostics.append({'code': code, 'path': key if code.startswith(('explicit_candidate', 'source_unit')) else 'source_facts',
                                'expected': expected, 'actual': len(rows) if isinstance(rows, list) and code == 'explicit_candidate_count' else None})
    return diagnostics
