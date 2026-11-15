"""Regression checks for misleading grading and repeated auth failures."""
import json

import pytest

from evals.features.runner import StubFeatureProvider, grade_case, load_dataset, run_suite


def test_existing_observable_wording_is_not_misclassified():
    data = load_dataset()
    case = data['cases'][1]
    output = {'requirements': [{'title': case['expected']['title'], 'description': case['input'],
                               'type': case['expected']['work_item_type'], 'priority': case['expected']['priority'],
                               'acceptance_criteria': '筛选后展示与所选团队对应的成员。',
                               'reason': '原文要求', 'clarification_questions': ['团队范围是什么？']}]}
    assert grade_case(case, output)['checks']['acceptance_criteria_has_observable_signal']


def test_top_level_questions_satisfy_production_refinement_contract():
    case = next(c for c in load_dataset()['cases'] if c['kind'] == 'refine')
    output = {'suggestions': {'acceptance_criteria': {'value': case['expected']['fact'],
                                                    'certainty': 'fact', 'reason': '原文'}},
              'clarification_questions': ['适用范围是什么？']}
    assert grade_case(case, output)['checks']['uncertainty_is_separate']


class AuthUnavailableProvider(StubFeatureProvider):
    async def chat_completion(self, messages, **kwargs):
        self.calls.append({'status': 'provider_error', 'sent': True, 'http_status': 503,
                           'upstream_reason': 'auth_unavailable', 'usage': None})
        raise RuntimeError('secret error body must never be retained')


@pytest.mark.asyncio
async def test_auth_failure_stops_external_calls_but_preserves_all_sample_rows():
    provider = AuthUnavailableProvider()
    report = await run_suite(load_dataset(), provider)
    assert len(provider.calls) == 3
    assert len(report['cases']) == len(load_dataset()['cases'])
    assert report['provider_auth_blocked']
    assert report['cases'][3]['error'] == 'provider_auth_unavailable_not_attempted'
    assert report['cases'][3]['provider_calls'] == []
    assert 'secret error body' not in json.dumps(report)


@pytest.mark.asyncio
async def test_structural_validity_is_distinct_from_field_quality():
    data = load_dataset()
    class WrongFieldProvider(StubFeatureProvider):
        async def chat_completion(self, messages, **kwargs):
            output = json.loads(await super().chat_completion(messages, **kwargs))
            if self.case and self.case['kind'] == 'create':
                output['requirements'][0]['priority'] = 'low' if self.case['expected']['priority'] != 'low' else 'high'
            return json.dumps(output)
    report = await run_suite(data, WrongFieldProvider())
    stats = report['summary']['by_feature']['create']
    assert stats['structural_validity_rate'] == 0  # Rejected candidates are not delivered outputs.
    assert stats['passed'] == 0
    from app.ai.requirement_generation import project_protocol
    cases = {case['id']: case for case in data['cases']}
    for row in report['cases']:
        if row['kind'] != 'create':
            continue
        assert row['error'] == 'RequirementGenerationError'
        assert row['generation']['attempts'][0]['errors'] == ['explicit_candidate_fields']
        case = cases[row['case_id']]
        raw = row['generation']['attempts'][0]['candidate']
        projected = project_protocol(raw, {'raw_text': case['input']}, 'create')
        verdict = grade_case(case, projected)
        assert verdict['checks']['structured_intake_schema']
        assert not verdict['checks']['priority_matches_expected']


def test_malformed_shape_and_dependency_cycle_cannot_pass_or_crash_grader():
    case = next(c for c in load_dataset()['cases'] if c['kind'] == 'split')
    assert not grade_case(case, [])['passed']
    malformed = {'items': [{'id': [], 'type': 'story', 'depends_on': [{}], 'acceptance_criteria': ['验证结果']}],
                 'clarification_questions': [], 'assumptions': []}
    assert not grade_case(case, malformed)['passed']
    cycle = {'items': [{'id': 'a', 'type': 'story', 'depends_on': ['b'], 'acceptance_criteria': ['验证结果']},
                       {'id': 'b', 'type': 'story', 'depends_on': ['a'], 'acceptance_criteria': ['验证结果']}]}
    assert not grade_case(case, cycle)['checks']['legal_children_and_dependencies']


def test_subtask_cannot_be_a_direct_epic_child():
    case = next(c for c in load_dataset()['cases'] if c['kind'] == 'split')
    rows = [{'id': 'a', 'type': 'subtask', 'depends_on': [], 'acceptance_criteria': ['验证结果']},
            {'id': 'b', 'type': 'story', 'depends_on': [], 'acceptance_criteria': ['验证结果']}]
    assert not grade_case(case, {'items': rows})['checks']['legal_children_and_dependencies']


@pytest.mark.asyncio
async def test_saved_completion_replay_uses_product_parser_without_new_calls():
    from copy import deepcopy
    from evals.features.runner import regrade_report
    data = load_dataset()
    provider = StubFeatureProvider()
    original = await run_suite(data, provider)
    count = len(provider.calls)
    previous = deepcopy(original)
    previous['cases'][0]['output'] = {'raw_response': '```json\n' + json.dumps(original['cases'][0]['output']) + '\n```'}
    result = regrade_report(previous, data)
    assert result['cases'][0]['status'] == 'passed'
    assert result['cases'][0]['original_output'] == previous['cases'][0]['output']
    assert len(provider.calls) == count
    assert result['summary']['by_feature']['create']['passed'] == 20
    with pytest.raises(ValueError, match='identical dataset'):
        regrade_report(previous, {**data, 'version': 'changed'})


@pytest.mark.parametrize("criterion", ["项目设置中可查看修改人", "项目负责人可导出当前迭代事项", "迭代结转前可预览未完成事项"])
def test_observable_actions_do_not_require_a_fixed_result_word(criterion):
    case = load_dataset()["cases"][0]
    output = {"requirements": [{"title": "事实", "type": "requirement", "priority": "high",
                               "acceptance_criteria": criterion, "reason": "原文", "clarification_questions": []}]}
    assert grade_case(case, output)["checks"]["acceptance_criteria_has_observable_signal"]


def test_unanswered_question_is_not_an_observable_acceptance_condition():
    case = next(c for c in load_dataset()["cases"] if c["kind"] == "refine")
    output = {"suggestions": {"acceptance_criteria": {"value": "待确认显示结果的格式", "certainty": "question", "reason": "未知"}}, "clarification_questions": ["格式是什么？"]}
    assert not grade_case(case, output)["checks"]["acceptance_criteria_has_observable_signal"]


@pytest.mark.parametrize('missing', ['需求', '缺陷'])
def test_split18_losing_either_link_fails_even_when_reason_quotes_source(missing):
    case = next(c for c in load_dataset()['cases'] if c['id'] == 'split-18')
    output = {'items': [
        {'id': 'a', 'type': 'story', 'depends_on': [], 'story_points': None,
         'acceptance_criteria': ['测试用例关联' + ('缺陷' if missing == '需求' else '需求')],
         'reason': case['expected']['fact']},
        {'id': 'b', 'type': 'task', 'depends_on': ['a'], 'story_points': None,
         'acceptance_criteria': ['验证已关联的测试用例'], 'reason': case['expected']['fact']}],
        'clarification_questions': [], 'assumptions': []}
    verdict = grade_case(case, output)
    assert verdict['human_review'] == 'pending'
    assert not verdict['checks']['fact_atom_' + ('requirement-link' if missing == '需求' else 'defect-link')]


def test_split18_separate_link_criteria_do_not_require_original_compound_sentence():
    case = next(c for c in load_dataset()['cases'] if c['id'] == 'split-18')
    output = {'items': [{'id': str(i), 'type': 'story', 'depends_on': [], 'story_points': None,
                         'acceptance_criteria': ['测试用例关联' + target]} for i, target in enumerate(['被测需求', '缺陷'])]}
    verdict = grade_case(case, output)
    assert verdict['passed']
    assert not verdict['legacy_source_fact_exact_match']


def test_split15_marking_must_be_observable_not_just_in_title_or_reason():
    case = next(c for c in load_dataset()['cases'] if c['id'] == 'split-15')
    output = {'items': [{'id': str(i), 'type': 'story', 'depends_on': [], 'story_points': None,
                         'title': case['expected']['fact'], 'reason': case['expected']['fact'],
                         'acceptance_criteria': ['依赖图发现循环依赖时阻止保存']} for i in range(2)]}
    assert not grade_case(case, output)['checks']['fact_atom_cycle-marked']


@pytest.mark.asyncio
async def test_replay_preserves_first_checks_and_counts_without_new_calls():
    from evals.features.runner import regrade_report
    dataset = load_dataset()
    report = await run_suite(dataset, StubFeatureProvider())
    replayed = regrade_report(report, dataset)
    assert replayed['summary']['cases'] == 64
    assert replayed['summary']['model_calls_attempted_this_run'] == 0
    assert replayed['summary']['reused_cases'] == 64
    assert replayed['cases'][0]['original_checks'] == report['cases'][0]['checks']
    assert report['freeze_unchanged']


@pytest.mark.parametrize('case_id,criterion', [
    ('create-02', '管理员能够根据团队筛选成员清单，筛选结果可见。'),
    ('create-05', '搜索结果根据创建时间从新到旧排序。'),
    ('create-06', '用户能够取消未提交的工时记录，记录撤销成功。'),
    ('create-11', '邮件中包含事项号以及事项标题。'),
    ('create-15', '依赖图高亮循环依赖，发现循环依赖时拒绝保存。'),
])
def test_fixed_synonym_groups_accept_rewording_without_exact_sentence(case_id, criterion):
    case = next(c for c in load_dataset()['cases'] if c['id'] == case_id)
    output = {'requirements': [{'title': '验证事实', 'type': case['expected']['work_item_type'],
                               'priority': case['expected']['priority'], 'acceptance_criteria': criterion,
                               'reason': '依据输入', 'clarification_questions': ['范围是什么？']}]}
    verdict = grade_case(case, output)
    assert verdict['passed']
    assert not verdict['legacy_source_fact_exact_match']


@pytest.mark.parametrize('case_id,criterion,atom', [
    ('create-02', '管理员可筛选成员列表，结果可见。', 'team-filter'),
    ('create-06', '用户可撤销工时记录，撤销成功。', 'unsubmitted'),
    ('create-09', '负责人可导出当前迭代事项，导出成功。', 'actor'),
    ('create-11', '邮件中包含事项标题。', 'mail-key'),
    ('create-13', '报表按日期汇总已登记工时。', 'working-days'),
    ('create-16', '成员负荷视图显示可用工时。', 'weekly'),
])
def test_missing_required_subject_object_or_restriction_fails_despite_quoted_reason(case_id, criterion, atom):
    case = next(c for c in load_dataset()['cases'] if c['id'] == case_id)
    output = {'requirements': [{'title': case['expected']['fact'], 'type': case['expected']['work_item_type'],
                               'priority': case['expected']['priority'], 'acceptance_criteria': criterion,
                               'reason': case['expected']['fact'], 'clarification_questions': ['范围是什么？']}]}
    verdict = grade_case(case, output)
    assert verdict['human_review'] == 'pending'
    assert not verdict['checks']['fact_atom_' + atom]


@pytest.mark.parametrize('certainty,covered', [('fact', True), ('assumption', True), ('question', False)])
def test_source_fact_coverage_accepts_adoptable_assumptions_but_not_questions(certainty, covered):
    case = next(c for c in load_dataset()['cases'] if c['id'] == 'refine-06')
    output = {'suggestions': {'acceptance_criteria': {
        'value': '用户能够撤销尚未提交的工时记录，撤销后记录不可见。',
        'certainty': certainty, 'reason': '来源行为明确，撤销后呈现是待确认推导。'}},
        'clarification_questions': ['撤销后如何呈现？']}
    checks = grade_case(case, output)['checks']
    assert checks['fact_atom_actor'] is covered
    assert checks['fact_atom_unsubmitted'] is covered
    assert checks['fact_atom_object'] is covered
    assert checks['fact_atom_cancel'] is covered


@pytest.mark.asyncio
async def test_default_trials_run_each_case_once_and_keep_graded_results():
    data = load_dataset()
    provider = StubFeatureProvider()
    report = await run_suite(data, provider)
    baseline = await run_suite(data, StubFeatureProvider(), trials=1)
    assert len(report['cases']) == len(data['cases'])
    assert all(row['status'] == 'passed' for row in report['cases'])
    assert {row['trials'] for row in report['cases']} == {1}
    assert {row['passed_trials'] for row in report['cases']} == {1}
    assert [row['status'] for row in report['cases']] == [row['status'] for row in baseline['cases']]
    assert report['summary']['by_feature'] == baseline['summary']['by_feature']
    assert [stats['samples'] for stats in report['summary']['by_feature'].values()] == [20, 20, 24]
    assert report['summary']['by_feature']['create']['passed'] == 20


@pytest.mark.asyncio
async def test_trials_repeat_every_case_and_report_trial_counts():
    data = load_dataset()
    baseline_provider = StubFeatureProvider()
    await run_suite(data, baseline_provider)
    provider = StubFeatureProvider()
    report = await run_suite(data, provider, trials=2)
    assert len(provider.calls) == 2 * len(baseline_provider.calls)
    assert len(report['cases']) == len(data['cases'])
    assert all(row['trials'] == 2 and row['passed_trials'] == 2 for row in report['cases'])
    assert all(row['status'] == 'passed' for row in report['cases'])
    assert report['summary']['trials_per_case'] == 2
    assert report['summary']['success_rate_all_trials'] == 1.0


@pytest.mark.asyncio
async def test_case_passes_only_when_every_trial_passes():
    from evals.features.runner import select_cases
    data = select_cases(load_dataset(), ['create-15'])

    class SecondTrialFails(StubFeatureProvider):
        def __init__(self):
            super().__init__()
            self.seen: dict[str, int] = {}

        async def chat_completion(self, messages, **kwargs):
            case_id = str(self.case['id']) if self.case else ''
            self.seen[case_id] = self.seen.get(case_id, 0) + 1
            if self.seen[case_id] > 1:
                self.calls.append({'status': 'provider_error', 'sent': True, 'usage': None})
                raise RuntimeError('transient upstream failure')
            return await super().chat_completion(messages, **kwargs)

    report = await run_suite(data, SecondTrialFails(), trials=2)
    assert len(report['cases']) == 1
    row = report['cases'][0]
    assert row['trials'] == 2 and row['passed_trials'] == 1
    assert row['status'] != 'passed'
    assert report['summary']['success_rate_all_trials'] == 0.5


@pytest.mark.asyncio
async def test_trials_must_be_positive():
    with pytest.raises(ValueError, match='trials 必须大于零'):
        await run_suite(load_dataset(), StubFeatureProvider(), trials=0)



def _atom_case(kind: str = 'create') -> dict:
    return {
        'id': 'channel-fixture',
        'kind': kind,
        'input': '管理员可以筛选成员',
        'provenance': 'synthetic',
        'expected': {'fact': '管理员可以筛选成员', 'title': '筛选成员', 'work_item_type': 'requirement',
                     'priority': 'high', 'parent_type': 'epic', 'child_count': 1},
        'semantic_annotation': {'required_fact_atoms': [
            {'id': 'atom-1', 'all_of': ['管理员'], 'any_of': ['筛选', '过滤']},
        ]},
    }


def _create_output(criteria, facts, text: str = '结果可见。') -> dict:
    return {
        'requirements': [{
            'title': '筛选成员', 'type': 'requirement', 'priority': 'high',
            'acceptance_criteria': text, 'reason': '原文', 'clarification_questions': [],
            'provenance': {'version': 2, 'source_facts': facts, 'criteria': criteria},
        }],
        'source_facts': facts,
    }


def test_fact_atom_reference_channel_uses_quotes_cited_by_adopted_criteria():
    facts = [{'id': 'f1', 'quote': '管理员可以筛选成员'}, {'id': 'f2', 'quote': '结果需要保留'}]
    output = _create_output([{'index': 0, 'fact_ids': ['f1']}], facts)
    verdict = grade_case(_atom_case(), output)
    assert not verdict['checks']['fact_atom_atom-1']
    assert verdict['atom_channels']['atom-1'] == 'fact_ref'
    assert 'atom-1' in verdict['lexical_false_negatives']


def test_unreferenced_quote_does_not_satisfy_the_atom():
    facts = [{'id': 'f1', 'quote': '管理员可以筛选成员'}, {'id': 'f2', 'quote': '结果需要保留'}]
    output = _create_output([{'index': 0, 'fact_ids': ['f2']}], facts)
    verdict = grade_case(_atom_case(), output)
    assert not verdict['checks']['fact_atom_atom-1']
    assert verdict['atom_channels']['atom-1'] == 'none'


def test_literal_channel_is_unchanged_when_the_text_has_the_atom_terms():
    facts = [{'id': 'f1', 'quote': '管理员可以筛选成员'}]
    output = _create_output([{'index': 0, 'fact_ids': ['f1']}], facts, text='管理员可以筛选成员。')
    verdict = grade_case(_atom_case(), output)
    assert verdict['checks']['fact_atom_atom-1']
    assert verdict['atom_channels']['atom-1'] == 'literal'


def test_output_without_fact_references_behaves_as_before():
    output = _create_output([], [])
    verdict = grade_case(_atom_case(), output)
    assert not verdict['checks']['fact_atom_atom-1']
    assert verdict['atom_channels']['atom-1'] == 'none'


def test_split_items_expose_the_reference_channel_per_row():
    case = _atom_case('split')
    case['expected'] = {'fact': '管理员可以筛选成员', 'title': '筛选成员', 'child_count': 1, 'parent_type': 'epic'}
    output = {
        'items': [{
            'id': 'a', 'type': 'story', 'depends_on': [], 'story_points': None,
            'acceptance_criteria': ['结果可见。'],
            'provenance': {'version': 2, 'criteria': [{'index': 0, 'fact_ids': ['f1']}],
                           'source_facts': [{'id': 'f1', 'quote': '管理员可以筛选成员'}]},
        }],
        'clarification_questions': [], 'assumptions': [],
        'source_facts': [{'id': 'f1', 'quote': '管理员可以筛选成员'}],
    }
    verdict = grade_case(case, output)
    assert verdict['atom_channels']['atom-1'] == 'fact_ref'

