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
    strings = source_strings(source)
    ids = set()
    positions = []
    for fact in facts:
        if not isinstance(fact, dict) or not isinstance(fact.get('id'), str) or not fact['id'] or fact['id'] in ids:
            errors.append('fact_id')
            continue
        ids.add(fact['id'])
        quote = fact.get('quote')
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
    covered = set()
    for row in rows:
        if not isinstance(row, dict):
            errors.append('candidate_shape')
            continue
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
            if not refs:
                errors.append('fact_without_reference')
                continue
            mappings.append({'index': len(texts), 'fact_ids': refs, 'certainty': certainty,
                             'reason': criterion['reason'], 'review_status': 'model_claim'})
            texts.append(text.strip())
            covered.update(refs)
        if not texts:
            errors.append('no_confirmed_criteria')
        provenance = {'version': 2, 'source_facts': positions, 'criteria': mappings,
                      'pending_criteria': pending, 'review_status': 'model_claim',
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
                             'validation': 'traceability_only', 'content_calls': 1, 'protocol_assignments': protocol_assignments}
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
               for row in rows):
            raise RequirementGenerationError(['candidate_schema'])
