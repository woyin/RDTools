"""Offline seam checks for real-service evaluation and result-set scoring."""
import json

import pytest

from evals.management.runner import load_dataset, run_suite, scoped_rql, stable_id


class EvaluationFixtureProvider:
    model = 'offline-fixture'

    def __init__(self, *, wrong_query=False, outsider=False):
        self.cases = iter(load_dataset()['cases'])
        self.calls = []
        self.wrong_query = wrong_query
        self.outsider = outsider

    def redact(self, value):
        return value

    async def chat_completion(self, messages, **kwargs):
        case = next(self.cases)
        if case['kind'] == 'duplicates':
            output = {'duplicates': [{'id': str(stable_id(item)), 'similarity': 1, 'reason': 'fixture'}
                                     for item in case['expected_ids']]}
            if self.outsider:
                output['duplicates'].append({'id': str(stable_id('hidden-item-1'))})
        elif case['kind'] == 'nl_query':
            output = {'rql': "type = 'idea'" if self.wrong_query else case['expected_rql']}
        else:
            expected = case['expected']
            owner = str(stable_id(expected['owner']))
            output = {'best_match': owner, 'recommendations': [{'user_id': owner}],
                      'suggested_type': expected['type'], 'suggested_priority': expected['priority']}
        self.calls.append({'usage': None})
        return json.dumps(output)

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


@pytest.mark.asyncio
async def test_management_suite_uses_real_services_and_isolated_corpus():
    report = await run_suite(load_dataset(), EvaluationFixtureProvider(outsider=True))
    assert report['no_formal_writes']
    assert report['summary']['duplicates']['top5_recall'] == 1
    assert report['summary']['duplicates']['false_positives'] == 0
    assert report['summary']['nl_query']['check_rates']['exact_result_set'] == 1
    assert report['summary']['triage']['passed'] == 30
    assert all(row['human_review'] == 'pending' for row in report['cases'])


@pytest.mark.asyncio
async def test_executable_but_wrong_query_is_a_quality_failure():
    report = await run_suite(load_dataset(), EvaluationFixtureProvider(wrong_query=True))
    rates = report['summary']['nl_query']['check_rates']
    assert rates['executable'] == 1
    assert rates['exact_result_set'] == 0


def test_project_scope_wraps_or_before_ordering():
    assert scoped_rql("type = 'bug' OR status = 'done' ORDER BY key DESC", 'EVAL') == (
        "(type = 'bug' OR status = 'done') AND project = 'EVAL' ORDER BY key DESC"
    )


@pytest.mark.parametrize('mismatch', ['model', 'dataset_hash'])
def test_resume_rejects_changed_inputs_before_any_model_call(tmp_path, monkeypatch, mismatch):
    import sys
    from evals.config import ModelConfig
    from evals.management import runner
    previous = {'model': 'offline-fixture', 'dataset_hash': runner.digest(load_dataset())}
    previous[mismatch] = 'changed'
    source = tmp_path/'old.json'
    source.write_text(json.dumps(previous))
    monkeypatch.setattr(runner, 'load_model_config', lambda *a, **k: ModelConfig('https://example.test/v1', 'offline-fixture', 'test-key'))
    monkeypatch.setattr(runner, 'EvaluationProvider', lambda *a, **k: pytest.fail('No network call allowed'))
    monkeypatch.setattr(sys, 'argv', ['runner', '--output', str(tmp_path/'new'), '--resume-from', str(source)])
    with pytest.raises(SystemExit) as result:
        runner.main()
    assert result.value.code == 2
