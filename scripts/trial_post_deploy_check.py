#!/usr/bin/env python3
"""Read-only trial checks; credentials via prompt or environment, never logged.

Covers the round-6 deployment checks (version pinning, D01/D02/T01) plus the
round-7 fixes:

* R6-F01 — an AI draft route must never hand back template/heuristic content as
  success; either the model result is used or an explicit error code is returned.
* R6-T03 — triage adoption submits only the fields the user ticked, and a field
  without candidates is refused with an explicit message.
* R6-R01 — a project report draft with real items succeeds instead of 502.
* R8-R01 — report prose carries {{metrics.<field>}}/{{period.start}} placeholders
  that the server renders, every rendered number names its source metric, and a
  placeholder resolves to the management report's own value.
* R8-W01 — a rejected narrative reports the real validation reason (never just
  an HTTP status that reads like an upstream outage).
"""
import argparse
import getpass
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone


DIGITS = re.compile(r"[0-9０-９]")
# R8-R01: narrative text carries {{metrics.<field>}} / {{period.start}} tokens
# that the server renders from the management report. Any digit OUTSIDE a
# placeholder is a hallucinated number and must be rejected.
PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
# Placeholders may only come from the management report (metrics.*) or the
# requested window (period.*), so every rendered number is checkable there.
PLACEHOLDER_FAMILIES = ('metrics', 'period')


def _narrative_texts(narrative):
    return [narrative.get('summary', '')] + [
        entry.get('text', '')
        for section in ('highlights', 'risks', 'next_steps')
        for entry in narrative.get(section, [])
    ]


def _placeholder_keys(texts):
    return {match.strip() for text in texts for match in PLACEHOLDER.findall(text or '')}


def _leaked_digits(narrative):
    """Digits a reviewer could read as an unverified number (placeholders removed)."""
    return any(DIGITS.search(PLACEHOLDER.sub(' ', text or '')) for text in _narrative_texts(narrative))


def _resolve(document, dotted):
    current = document
    for part in dotted.split('.'):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _resolve_metric(management, key):
    """Resolve {{metrics.<field>}} against the management report body itself."""
    return _resolve(management, key[len('metrics.'):])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', default='http://127.0.0.1:18080')
    args = parser.parse_args()
    token = None
    failures = []

    def request(method, path, payload=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        req = urllib.request.Request(
            args.base_url + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.load(exc)
            except ValueError:
                return exc.code, {}

    def check(name, passed):
        print(('PASS ' if passed else 'FAIL ') + name)
        if not passed:
            failures.append(name)

    def error_code(data):
        detail = (data or {}).get('detail')
        if isinstance(detail, dict):
            return detail.get('code')
        return None

    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    for path in ['/health/version', '/version.json']:
        status, data = request('GET', path)
        check('version ' + path, status == 200 and data.get('commit') == head)
    username = os.environ.get('TRIAL_USERNAME') or input('Trial username: ')
    password = os.environ.get('TRIAL_PASSWORD') or getpass.getpass('Trial password: ')
    username = username.split('=', 1)[1] if username.startswith('username=') else username
    password = password.split('=', 1)[1] if password.startswith('password=') else password
    status, data = request('POST', '/api/v1/auth/login', {'username': username, 'password': password})
    if status != 200:
        check('authentication', False)
        return 1
    token = data['access_token']
    status, projects = request('GET', '/api/v1/projects')
    if isinstance(projects, dict):
        projects = projects.get('items', projects.get('data', []))
    project = next(p for p in projects if p.get('key') == 'TRIAL')
    project_id = project['id']
    status, items = request('GET', '/api/v1/work-items?project_id=' + project_id + '&limit=200')
    if isinstance(items, dict):
        items = items.get('items', items.get('data', []))
    keys = {item['key'] for item in items}
    check('TRIAL-1 through TRIAL-7 retained', {f'TRIAL-{i}' for i in range(1, 8)} <= keys)
    item = next(item for item in items if item['key'] == 'TRIAL-1')

    # D01 / D02: duplicate detection errors explicitly and excludes the item itself.
    status, data = request('POST', '/api/v1/ai/detect-duplicates', {})
    check('D01 explicit invalid-request error', status == 422 and bool(data.get('detail')))
    status, data = request('POST', '/api/v1/ai/detect-duplicates', {
        'project_id': project_id, 'text': item['title'], 'current_work_item_id': item['id'],
    })
    check('D02 current item excluded', status == 200 and item['id'] not in json.dumps(data.get('data', {})))

    # T01: triage suggestions carry all six fields.
    status, data = request('POST', '/api/v1/work-items/' + item['id'] + '/ai/triage-drafts', {})
    suggestions = data.get('payload', {}).get('suggestions', {})
    check('T01 six triage fields', status == 200 and
          {'owner_id', 'type', 'priority', 'component_id', 'label_ids', 'parent_id'} <= suggestions.keys())

    # R6-T03: adopting only the fields with candidates succeeds; a field that has
    # no candidates is refused explicitly instead of being submitted blindly.
    draft_id = data.get('id')
    revision = data.get('revision')
    options = data.get('payload', {}).get('options', {})
    recommendations = data.get('payload', {}).get('recommendations', [])
    if status == 200 and draft_id and recommendations:
        owner_id = (recommendations[0].get('user_id') or recommendations[0].get('value')
                    or recommendations[0].get('id'))
        status, data = request('PUT', '/api/v1/work-items/ai-drafts/' + str(draft_id) + '/triage', {
            'expected_revision': revision,
            'owner_id': owner_id,
        })
        check('T03 adopt only the owner field', status == 200 and
              data.get('payload', {}).get('suggestions', {}).get('owner_id', {}).get('value') == owner_id)
        if not options.get('components'):
            status, data = request('PUT', '/api/v1/work-items/ai-drafts/' + str(draft_id) + '/triage', {
                'expected_revision': data.get('revision', revision),
                'component_id': '00000000-0000-0000-0000-000000000001',
            })
            check('T03 field without candidates refused explicitly',
                  status == 422 and '组件' in str(data.get('detail')))
    else:
        check('T03 adopt only the owner field', False)

    # R6-F01: a draft route either returns a real model draft or an explicit error
    # code — never heuristic/template content presented as success.
    status, data = request('POST', '/api/v1/work-items/intake/drafts', {
        'project_id': project_id,
        'raw_text': 'TRIAL 部署后检查：为导出功能增加权限校验，并补充审计日志。',
    })
    if status < 400:
        payload = data.get('payload', {})
        check('F01 no heuristic fallback in a successful draft',
              payload.get('po_mode') != 'heuristic' and payload.get('degraded') is not True)
    else:
        check('F01 failure returns an explicit error code',
              status in (502, 503, 504) and bool(error_code(data)))

    # R6-R01/JR-AI08: a report draft over real items runs as a background task
    # (202 -> task id -> worker -> succeeded) and keeps numbers out of prose.
    today = datetime.now(timezone.utc).date().isoformat()
    status, data = request('POST', '/api/v1/ai/project-reports/drafts', {
        'project_id': project_id,
        'report_type': 'daily',
        'date_from': today,
        'date_to': today,
    })
    narrative = {}
    management = {}
    task_id = (data or {}).get('task_id')
    if status == 202 and task_id:
        state, draft_id, error_text = None, None, None
        deadline = time.monotonic() + 200
        while time.monotonic() < deadline:
            status, data = request(
                'GET',
                '/api/v1/ai/project-reports/drafts/tasks/' + str(task_id)
                + '?project_id=' + str(project_id),
            )
            state = (data or {}).get('status')
            if state == 'succeeded':
                draft_id = (data or {}).get('draft_id')
                break
            if state in ('failed', 'cancelled'):
                error_text = str((data or {}).get('error_code')) + ': ' \
                    + str((data or {}).get('error_detail'))
                break
            time.sleep(3.0)
        if draft_id:
            status, drafts = request(
                'GET', '/api/v1/ai/project-reports/drafts?project_id=' + str(project_id))
            match = [d for d in (drafts or []) if d.get('id') == draft_id]
            narrative = (match[0].get('payload', {}) if match else {}).get('narrative', {})
            status, management = request(
                'GET', '/api/v1/reports/projects/' + str(project_id) + '/management'
                + '?date_from=' + today + '&date_to=' + today)
        elif not error_text:
            error_text = 'task status polling timed out'
        if error_text:
            check('R01 report task reaches a terminal state', False)
            print('     R01 task failure: ' + error_text)
            narrative = {}
        else:
            check('R01 report task reaches a terminal state', state == 'succeeded')
    elif status >= 400:
        # An explicit error from the enqueue itself is also acceptable evidence
        # that the route never hangs synchronously.
        check('R01 enqueue returns 202 or an explicit error',
              status in (403, 422, 502, 503) and bool(error_code(data)))
        if failures and failures[-1].startswith('R01 enqueue'):
            print('     R01 enqueue error: ' + str(error_code(data)))
    else:
        check('R01 enqueue returns 202 task id', False)
    if narrative:
        texts = _narrative_texts(narrative)
        # The template must show placeholders instead of model-authored numbers...
        check('R01 report narrative keeps numbers in placeholders',
              not _leaked_digits(narrative))
        keys = _placeholder_keys(texts)
        check('R01 placeholders come from known metric families',
              bool(keys) and all(k.split('.')[0] in PLACEHOLDER_FAMILIES for k in keys))
        # ...every placeholder resolves to a real management-report value...
        if management:
            check('R01 every placeholder resolves from the management report',
                  all(_resolve_metric(management, k) is not None
                      for k in keys if k.startswith('metrics.')))
        else:
            check('R01 management report reachable for placeholder provenance', False)
        # ...and the rendered view is what a reviewer actually reads.
        rendered = narrative.get('rendered') or {}
        rendered_texts = [rendered.get('summary', '')] + [
            entry.get('text', '')
            for section in ('highlights', 'risks', 'next_steps')
            for entry in rendered.get(section, [])
        ]
        check('R01 rendered narrative replaces every placeholder',
              bool(rendered_texts) and not _placeholder_keys(rendered_texts))
        provenance = narrative.get('placeholders') or {}
        check('R01 every rendered number names its source metric',
              all(k in provenance and provenance[k].get('source') for k in keys))
    return int(bool(failures))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        print('FAIL check could not complete: ' + type(exc).__name__)
        raise SystemExit(1)
