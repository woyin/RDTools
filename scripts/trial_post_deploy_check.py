#!/usr/bin/env python3
"""Read-only trial checks; credentials via prompt or environment, never logged."""
import argparse
import getpass
import json
import os
import subprocess
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', default='http://127.0.0.1:18080')
    args = parser.parse_args()
    token = None
    failures = []

    def request(path, payload=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        req = urllib.request.Request(args.base_url + path, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, json.load(exc)

    def check(name, passed):
        print(('PASS ' if passed else 'FAIL ') + name)
        if not passed:
            failures.append(name)

    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    for path in ['/health/version', '/version.json']:
        status, data = request(path)
        check('version ' + path, status == 200 and data.get('commit') == head)
    username = os.environ.get('TRIAL_USERNAME') or input('Trial username: ')
    password = os.environ.get('TRIAL_PASSWORD') or getpass.getpass('Trial password: ')
    status, data = request('/api/v1/auth/login', {'username': username, 'password': password})
    if status != 200:
        check('authentication', False)
        return 1
    token = data['access_token']
    status, projects = request('/api/v1/projects')
    if isinstance(projects, dict):
        projects = projects.get('items', projects.get('data', []))
    project = next(p for p in projects if p.get('key') == 'TRIAL')
    project_id = project['id']
    status, items = request('/api/v1/work-items?project_id=' + project_id + '&limit=200')
    if isinstance(items, dict):
        items = items.get('items', items.get('data', []))
    keys = {item['key'] for item in items}
    check('TRIAL-1 through TRIAL-7 retained', {f'TRIAL-{i}' for i in range(1, 8)} <= keys)
    item = next(item for item in items if item['key'] == 'TRIAL-1')
    status, data = request('/api/v1/ai/detect-duplicates', {})
    check('D01 explicit invalid-request error', status == 422 and bool(data.get('detail')))
    status, data = request('/api/v1/ai/detect-duplicates', {'project_id': project_id, 'text': item['title'], 'current_work_item_id': item['id']})
    check('D02 current item excluded', status == 200 and item['id'] not in json.dumps(data.get('data', {})))
    status, data = request('/api/v1/work-items/' + item['id'] + '/ai/triage-drafts', {})
    suggestions = data.get('payload', {}).get('suggestions', {})
    check('T01 six triage fields', status == 200 and {'owner_id', 'type', 'priority', 'component_id', 'label_ids', 'parent_id'} <= suggestions.keys())
    return int(bool(failures))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        print('FAIL check could not complete: ' + type(exc).__name__)
        raise SystemExit(1)
