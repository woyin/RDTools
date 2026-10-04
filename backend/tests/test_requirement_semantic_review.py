"""Semantic conclusions are output-bound reviews, not keyword scores."""
from copy import deepcopy

import pytest

from evals.features.runner import grade_case, load_dataset, select_cases
from evals.features.semantic import apply_review, summarize_reviews
from evals.provider import digest


def test_review_rejects_missing_action_and_does_not_transfer_to_new_output():
    output = {'items': [{'acceptance_criteria': ['识别循环并阻止保存']}]}
    review = {'output_hash': digest(output), 'facts_total': 2, 'claims_total': 2,
              'questions_total': 0, 'useful_questions': 0,
              'findings': [{'category': 'missing_fact', 'severity': 'medium', 'evidence': '识别不是可见标记'}]}
    assert apply_review(output, review)['status'] == 'failed'
    with pytest.raises(ValueError, match='output hash'):
        apply_review({'items': []}, review)


@pytest.mark.parametrize('category', ['unsupported_rule', 'reversed_meaning', 'certainty_error', 'dependent_criterion', 'hard_constraint'])
def test_calibration_negative_findings_fail(category):
    output = {'criterion': '仅管理员可用'}
    review = {'output_hash': digest(output), 'facts_total': 1, 'claims_total': 1,
              'questions_total': 0, 'useful_questions': 0,
              'findings': [{'category': category, 'severity': 'medium', 'evidence': '可用不蕴含仅可用'}]}
    assert apply_review(output, review)['status'] == 'failed'
    review['findings'] = []
    assert apply_review(output, review)['status'] == 'passed'


def test_disputed_is_not_a_pass_and_metrics_have_explicit_denominators():
    output = {'criterion': '可观察时间'}
    review = {'output_hash': digest(output), 'facts_total': 2, 'claims_total': 3,
              'questions_total': 1, 'useful_questions': 1,
              'findings': [{'category': 'disputed', 'severity': 'medium', 'evidence': '呈现含义待判断'}]}
    result = apply_review(output, review)
    assert result['status'] == 'disputed'
    metrics = summarize_reviews([result])
    assert metrics['reviewed_cases'] == 1
    assert metrics['facts_denominator'] == 2
    assert metrics['claims_denominator'] == 3
    assert metrics['semantic_passed'] == 0


def test_selection_preserves_full_dataset_hash_and_rejects_unknown_ids():
    data = load_dataset()
    selected = select_cases(data, ['create-15', 'split-22'])
    assert selected['full_dataset_hash'] == digest(data)
    assert [c['id'] for c in selected['cases']] == ['create-15', 'split-22']
    with pytest.raises(ValueError):
        select_cases(data, ['missing'])


def test_sufficient_input_allows_no_questions():
    case = deepcopy(load_dataset()['cases'][0])
    output = {'requirements': [{'title': '找回账号', 'type': 'requirement', 'priority': 'high',
                               'acceptance_criteria': '用户可通过邮箱验证码找回账号。',
                               'reason': '原文', 'clarification_questions': []}]}
    assert grade_case(case, output)['checks']['questions_preserved']


def test_calibration_fixtures_have_positive_and_negative_evidence():
    import json
    from pathlib import Path
    pairs = json.loads(Path('evals/datasets/requirement_semantic_calibration.json').read_text())['pairs']
    for pair in pairs:
        for polarity in ('positive', 'negative'):
            output = {'criterion': pair[polarity]}
            findings = [] if polarity == 'positive' else [{'category': pair['negative_category'], 'severity': 'medium', 'evidence': f"来源：{pair['source']}；候选：{pair[polarity]}"}]
            verdict = apply_review(output, {'output_hash': digest(output), 'facts_total': 1, 'claims_total': 1, 'questions_total': 0, 'useful_questions': 0, 'findings': findings})
            assert (verdict['status'] == 'passed') == (polarity == 'positive')


def test_all_created_rows_are_checked_not_just_first():
    case = deepcopy(load_dataset()['cases'][0])
    case['expected']['requirement_count'] = 2
    rows = [{'title': '找回账号', 'type': 'requirement', 'priority': 'high',
             'acceptance_criteria': '用户可通过邮箱验证码找回账号。', 'reason': '原文', 'clarification_questions': []} for _ in range(2)]
    rows[1]['priority'] = 'low'
    assert not grade_case(case, {'requirements': rows})['checks']['priority_matches_expected']


def test_holdout_frozen_counts_and_multi_item_expectations():
    from pathlib import Path
    data = load_dataset(Path('evals/datasets/ai_requirement_holdout.json'))
    assert [sum(c['kind'] == kind for c in data['cases']) for kind in ('create', 'refine', 'split')] == [10, 9, 9]
    assert all(3 <= len(c['expected']['items']) <= 6 for c in data['cases'] if c['kind'] == 'create')


@pytest.mark.asyncio
async def test_selected_single_feature_report_can_be_written(tmp_path):
    from evals.artifacts import EVAL_ARTIFACTS_DIR
    from evals.features.runner import StubFeatureProvider, run_suite, write_report
    selected = select_cases(load_dataset(), ['create-15'])
    report = await run_suite(selected, StubFeatureProvider())
    output = EVAL_ARTIFACTS_DIR / f'test-selected-{tmp_path.name}'
    try:
        write_report(report, output)
        assert output.with_suffix('.md').exists()
        assert report['full_dataset_hash'] == digest(load_dataset())
        assert report['summary']['semantic_first_product_success_rate'] == 1.0
    finally:
        output.with_suffix('.json').unlink(missing_ok=True)
        output.with_suffix('.md').unlink(missing_ok=True)
