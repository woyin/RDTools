"""Revalidate saved management completions without a provider, credentials or retries.

Cases whose old report did not retain raw completions remain explicitly inherited.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

os.environ['RDTOOLS_DOTENV_DISABLED'] = '1'

from app.ai.providers.base import AIProvider
from evals.features.runner import _freeze_metadata
from evals.management.runner import load_dataset, run_suite, summarize
from evals.provider import digest
from evals.artifacts import require_artifact_path


class SavedCompletions(AIProvider):
    def __init__(self, data: dict, source: dict):
        self.model = source['model']
        self.calls: list[dict] = []
        self.cases = iter(data['cases'])
        self.records = {row['case_id']: row for row in source['cases']}

    async def chat_completion(self, messages, **kwargs):
        case = next(self.cases)
        row = self.records[case['id']]
        if row['input'] != case['input']:
            raise ValueError('Saved input mismatch')
        call = row['provider_calls'][-1]
        if (kwargs.get('max_tokens') != call.get('max_tokens')
                or kwargs.get('reasoning_effort') != call.get('reasoning_effort')
                or (kwargs.get('response_format') or {}).get('type') != call.get('response_format_type')):
            raise ValueError('Saved generation parameters no longer applicable')
        self.calls.append({**call, 'sent': False, 'usage': None})
        return call['raw_response']

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)

    def redact(self, value):
        return value


async def replay(source_path: Path) -> dict:
    source = json.loads(source_path.read_text())
    data = load_dataset()
    if source['dataset_hash'] != digest(data):
        raise ValueError('Replay requires the identical dataset')
    available = {row['case_id'] for row in source['cases'] if row['error'] is None
                 and row['provider_calls'] and isinstance(row['provider_calls'][-1].get('raw_response'), str)}
    selected = {**data, 'cases': [case for case in data['cases'] if case['id'] in available]}
    frozen = _freeze_metadata()
    report = await run_suite(selected, SavedCompletions(selected, source))
    updates = {row['case_id']: row for row in report['cases']}
    records = []
    for old in source['cases']:
        row = updates.get(old['case_id'], dict(old))
        row['evidence_source'] = str(source_path)
        row['evidence_kind'] = 'saved_completion_current_service_replay' if old['case_id'] in updates else 'inherited_no_raw_completion_retained'
        row['first_pass_evidence'] = 'source retains earlier attempts; a saved success is not first-pass reliability'
        records.append(row)
    report.update(mode='saved_completion_replay_and_explicit_inherited_cases',
                  dataset_hash=digest(data), dataset=data, cases=records, summary=summarize(records),
                  model_calls_attempted_this_run=0, replayed_cases=len(updates), inherited_cases=len(records)-len(updates),
                  source_report=str(source_path), source_report_hash=digest(source),
                  freeze=frozen, freeze_unchanged=frozen == _freeze_metadata())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        args.output = require_artifact_path(args.output)
    except ValueError as exc:
        parser.error(str(exc))
    if args.output.exists():
        parser.error('Output exists; preserve historical reports')
    report = asyncio.run(replay(args.source))
    require_artifact_path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({key: report[key] for key in ['summary', 'replayed_cases', 'inherited_cases', 'model_calls_attempted_this_run', 'freeze_unchanged']}))
    return 0 if report['freeze_unchanged'] and all(all(row['checks'].values()) and row['error'] is None for row in report['cases']) else 1


if __name__ == '__main__':
    raise SystemExit(main())
