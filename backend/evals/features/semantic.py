"""Output-bound developer review: lexical matches never establish entailment."""
from __future__ import annotations

from typing import Any

from evals.provider import digest

CATEGORIES = {'missing_fact', 'unsupported_rule', 'reversed_meaning', 'certainty_error',
              'dependent_criterion', 'hard_constraint', 'disputed'}


def apply_review(output: dict, review: dict) -> dict[str, Any]:
    if review.get('output_hash') != digest(output):
        raise ValueError('semantic review output hash mismatch')
    for key in ('facts_total', 'claims_total', 'questions_total', 'useful_questions'):
        if type(review.get(key)) is not int or review[key] < 0:
            raise ValueError('review denominators must be nonnegative integers')
    if review['useful_questions'] > review['questions_total']:
        raise ValueError('useful questions exceeds denominator')
    findings = review.get('findings')
    if not isinstance(findings, list) or any(
        not isinstance(f, dict) or f.get('category') not in CATEGORIES
        or f.get('severity') not in {'low', 'medium', 'high'}
        or not isinstance(f.get('evidence'), str) or not f['evidence'].strip()
        for f in findings
    ):
        raise ValueError('every finding needs a category, severity and evidence')
    status = 'failed' if any(f['category'] != 'disputed' for f in findings) else ('disputed' if findings else 'passed')
    return {**review, 'status': status}


def summarize_reviews(reviews: list[dict]) -> dict:
    facts = sum(r['facts_total'] for r in reviews)
    claims = sum(r['claims_total'] for r in reviews)
    questions = sum(r['questions_total'] for r in reviews)
    missing = sum(f.get('count', 1) for r in reviews for f in r['findings'] if f['category'] == 'missing_fact')
    unsupported = sum(f.get('count', 1) for r in reviews for f in r['findings'] if f['category'] == 'unsupported_rule')
    return {'reviewed_cases': len(reviews), 'semantic_passed': sum(r['status'] == 'passed' for r in reviews),
            'disputed_cases': sum(r['status'] == 'disputed' for r in reviews),
            'facts_denominator': facts, 'missing_facts': missing,
            'fact_omission_rate': missing / facts if facts else None,
            'claims_denominator': claims, 'unsupported_claims': unsupported,
            'unsupported_rule_rate': unsupported / claims if claims else None,
            'questions_denominator': questions,
            'useful_question_rate': sum(r['useful_questions'] for r in reviews) / questions if questions else None,
            'hard_constraint_case_rate': sum(any(f['category'] == 'hard_constraint' for f in r['findings']) for r in reviews) / len(reviews) if reviews else None}
