import pytest

from app.ai.requirement_generation import project_protocol, RequirementGenerationError
from app.ai.requirement_source import generation_spec
from test_requirement_generation_protocol import candidate, service, ProtocolProvider


@pytest.mark.asyncio
@pytest.mark.parametrize('kind,forbidden', [('create', 'suggestions.acceptance_criteria'), ('refine', '第一子项必须澄清')])
async def test_operation_has_only_its_own_output_schema(kind, forbidden):
    provider = ProtocolProvider(candidate())
    generator = service(provider)
    try:
        if kind == 'create': await generator.parse_requirements('关系图标出回路并阻止保存')
        else: await generator.refine_work_item({'title': '关系图标出回路', 'description': '阻止保存', 'type': 'requirement'})
    except RequirementGenerationError:
        pass  # The fixture intentionally uses the create shape for both operations.
    system = provider.messages[0][0]['content']
    assert forbidden not in system
    assert '在原有结构上增加' not in system


def test_explicit_units_keep_composite_actions_and_field_controls_separate():
    source = {'raw_text': '以下每项各建一条事项。1. 库存不足时标出短缺并阻止出库（类别requirement，优先级critical）；2. 入库单保留批次号（类别task，优先级medium）。未说明负责人和工时，不得估填。'}
    spec = generation_spec(source, 'create')
    assert spec['required_count'] == 2
    assert spec['source_units'][0]['text'] == '库存不足时标出短缺并阻止出库'
    assert spec['source_units'][0]['fields'] == {'type': 'requirement', 'priority': 'critical'}
    assert all('优先级' not in s and '不得估填' not in s for s in spec['business_sources'])


def test_metadata_cannot_disguise_an_unmapped_business_fact():
    output = candidate()
    output['source_facts'][1].update(kind='field', source_path='work_item.priority')
    source = {'work_item': {'title': '关系图标出回路并阻止保存', 'priority': 'medium'}}
    with pytest.raises(RequirementGenerationError) as failure:
        project_protocol(output, {**source, 'generation_spec': generation_spec(source, 'refine')}, 'create')
    assert 'source_fact_kind' in failure.value.codes


def test_field_binding_is_verified_without_becoming_an_acceptance_criterion():
    output = candidate()
    output['field_bindings'] = [{'source_path': 'work_item.priority', 'value': 'medium'}]
    source = {'work_item': {'title': '关系图标出回路并阻止保存', 'priority': 'medium'}}
    result = project_protocol(output, {**source, 'generation_spec': generation_spec(source, 'refine')}, 'create')
    assert result['_generation']['field_bindings'] == output['field_bindings']
    assert 'medium' not in result['requirements'][0]['acceptance_criteria']
    output['field_bindings'][0]['value'] = 'high'
    with pytest.raises(RequirementGenerationError) as failure:
        project_protocol(output, source, 'create')
    assert 'field_binding' in failure.value.codes


def test_source_units_reject_wrong_owner_fields_and_lost_business_coverage():
    from copy import deepcopy
    source = {'raw_text': '以下每项各建一条事项。1. 关系图标出回路（类别change，优先级high）；2. 阻止保存（类别task，优先级low）。'}
    source['generation_spec'] = generation_spec(source, 'create')
    output = candidate()
    left = output['requirements'][0]
    left.update(source_unit_id='source-1')
    left['criteria'] = left['criteria'][:1]
    right = {**deepcopy(left), 'source_unit_id': 'source-2', 'type': 'task', 'priority': 'low',
             'criteria': [{'text': '不能保存', 'fact_ids': ['f2'], 'certainty': 'fact', 'reason': '原文'}]}
    output['requirements'].append(right)
    for index, fact in enumerate(output['source_facts']): fact['source_unit_id'] = f'source-{index + 1}'
    project_protocol(output, source, 'create')
    wrong = deepcopy(output); wrong['requirements'][1]['type'] = 'bug'
    with pytest.raises(RequirementGenerationError) as failure: project_protocol(wrong, source, 'create')
    assert 'source_unit_fields' in failure.value.codes
    wrong = deepcopy(output); wrong['requirements'][1]['criteria'][0]['fact_ids'] = ['f1']
    with pytest.raises(RequirementGenerationError) as failure: project_protocol(wrong, source, 'create')
    assert {'source_unit_reference', 'unmapped_source_facts'} <= set(failure.value.codes)


def test_repair_diagnostics_have_path_expected_and_actual():
    from app.ai.requirement_generation import repair_diagnostics
    source = {'raw_text': '请创建一条事项，类别明确为 change，优先级明确为 high。需求事实：关系图标出回路。'}
    source['generation_spec'] = generation_spec(source, 'create')
    output = candidate(); output['requirements'].append(output['requirements'][0].copy())
    output['source_facts'][0]['quote'] = '不存在'
    errors = repair_diagnostics(['explicit_candidate_count', 'source_quote'], output, source, 'create')
    assert errors[0] == {'code': 'explicit_candidate_count', 'path': 'requirements', 'expected': 1, 'actual': 2}
    assert errors[1]['path'] == 'source_facts[0].quote'
    assert errors[1]['actual'] == '不存在'


def test_only_explicitly_withdrawn_decision_is_background():
    spec = generation_spec({'work_item': {'description': '登记时填写产地；最终决定产地必填，早期建议可选已撤回。'}}, 'refine')
    assert spec['background_decisions'] == ['早期建议可选已撤回']
    assert spec['business_sources'] == ['登记时填写产地；最终决定产地必填']
    unresolved = generation_spec({'raw_text': '有人建议可选，尚未决定；需记录产地'}, 'create')
    assert unresolved['background_decisions'] == []
    assert unresolved['required_count'] is None
    assert '尚未决定' in unresolved['business_sources'][0]


def test_nested_bindings_cannot_escape_validation():
    output = candidate()
    output['requirements'][0]['field_bindings'] = [{'source_path': 'id', 'value': 'invented'}]
    with pytest.raises(RequirementGenerationError) as failure:
        project_protocol(output, {'raw_text': '关系图标出回路并阻止保存'}, 'create')
    assert 'field_binding_location' in failure.value.codes


def test_create_questions_must_be_strings_before_persistence():
    from app.ai.requirement_generation import validate_candidate
    output = {'requirements': [{'title': '保留记录', 'description': '保留记录', 'type': 'task',
                               'priority': 'medium', 'clarification_questions': [{'text': '范围？'}]}]}
    with pytest.raises(RequirementGenerationError) as failure:
        validate_candidate(output, 'create', {'raw_text': '保留记录'})
    assert failure.value.codes == ['candidate_schema']


def test_unmapped_repair_feedback_handles_malformed_references():
    from app.ai.requirement_generation import repair_diagnostics
    output = candidate()
    output['requirements'][0]['criteria'][0]['fact_ids'] = 1
    diagnostics = repair_diagnostics(['unmapped_source_facts'], output, {}, 'create')
    assert diagnostics[0]['actual'] == 'f1'


def test_schema_repair_points_to_actual_question_and_invalid_binding():
    from app.ai.requirement_generation import repair_diagnostics
    output = {'clarification_questions': [{'question': '展示吗？'}],
              'field_bindings': [{'source_path': 'revision', 'value': 3}]}
    errors = repair_diagnostics(['candidate_schema', 'field_binding'], output, {}, 'refine')
    assert errors[0] == {'code': 'candidate_schema', 'path': 'clarification_questions[0]',
                         'expected': 'string question', 'actual': {'question': '展示吗？'}}
    assert errors[1]['path'] == 'field_bindings[0]'
    assert errors[1]['expected']['allowed_original_fields'] == {}
    assert errors[1]['actual'] == output['field_bindings'][0]


@pytest.mark.asyncio
async def test_generation_revision_and_questions_match_operation_contract():
    provider = ProtocolProvider(candidate())
    output = await service(provider).parse_requirements('关系图标出回路并阻止保存')
    assert output['_generation']['protocol_revision'] == 4
    assert 'protocol_revision=4' in provider.messages[0][0]['content']
    assert '创建不输出field_bindings' in provider.messages[0][0]['content']
    assert '字符串数组' in provider.messages[0][0]['content']


def test_root_binding_alias_is_original_value_checked_and_preserves_raw():
    from copy import deepcopy
    source = {'work_item': {'title': '关系图标出回路并阻止保存', 'priority': 'medium', 'revision': 1}}
    output = candidate()
    output['field_bindings'] = [{'source_path': 'priority', 'original_value': 'medium'}]
    original = deepcopy(output)
    result = project_protocol(output, source, 'create')
    assert output == original
    assert result['_generation']['field_bindings'] == [{'source_path': 'work_item.priority', 'value': 'medium'}]
    assert result['_generation']['protocol_assignments'][0]['model_value'] == original['field_bindings'][0]


@pytest.mark.parametrize('binding,source', [
    ({'source_path': 'revision', 'value': 4}, {'work_item': {'revision': 1}}),
    ({'source_path': 'revision', 'value': True}, {'work_item': {'revision': 1}}),
    ({'source_path': 'id', 'value': 'source-1'}, {'raw_text': '关系图标出回路并阻止保存'}),
    ({'source_path': 'priority', 'value': 'medium'}, {'priority': 'high', 'work_item': {'priority': 'medium'}}),
    ({'source_path': 'priority', 'value': 'medium', 'original_value': 'high'}, {'work_item': {'priority': 'medium'}}),
])
def test_root_binding_alias_rejects_invented_conflicting_or_ambiguous_values(binding, source):
    output = candidate(); output['field_bindings'] = [binding]
    source = {**source, 'context': '关系图标出回路并阻止保存'}
    with pytest.raises(RequirementGenerationError) as failure:
        project_protocol(output, source, 'create')
    assert 'field_binding' in failure.value.codes
