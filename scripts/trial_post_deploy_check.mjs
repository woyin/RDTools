#!/usr/bin/env node
// Trial deployment checks. Credentials use environment variables or a hidden TTY prompt.
import { execFileSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { createInterface } from 'node:readline/promises';
import { fileURLToPath } from 'node:url';

const placeholder = /\{\{\s*([^{}]+?)\s*\}\}/g;
const digits = /[0-9０-９]/;
const nonempty = (value) => value != null && (typeof value === 'object' ? Object.keys(value).length > 0 : Boolean(value));
const texts = (narrative) => [narrative.summary ?? '', ...['highlights', 'risks', 'next_steps'].flatMap((section) => (narrative[section] ?? []).map((entry) => entry.text ?? ''))];
const keysIn = (values) => new Set(values.flatMap((value) => [...value.matchAll(placeholder)].map((match) => match[1].trim())));
function resolve(document, dotted) {
  let value = document;
  for (const part of dotted.split('.')) {
    if (!value || typeof value !== 'object' || Array.isArray(value) || !Object.hasOwn(value, part)) return null;
    value = value[part];
  }
  return value;
}
async function prompt(label, hidden = false) {
  if (!hidden) {
    const reader = createInterface({ input: process.stdin, output: process.stdout });
    try { return await reader.question(label); } finally { reader.close(); }
  }
  if (!process.stdin.isTTY) throw new Error('TRIAL_PASSWORD is required without an interactive terminal');
  process.stdout.write(label);
  process.stdin.setEncoding('utf8');
  process.stdin.setRawMode(true);
  process.stdin.resume();
  return new Promise((accept, reject) => {
    let value = '';
    function finish(error) {
      process.stdin.off('data', read);
      process.stdin.setRawMode(false);
      process.stdin.pause();
      process.stdout.write('\n');
      if (error) reject(error); else accept(value);
    }
    function read(chunk) {
      for (const char of chunk.toString('utf8')) {
        if (char === '\u0003') { finish(new Error('credential prompt cancelled')); return; }
        if (char === '\r' || char === '\n') { finish(); return; }
        if (char === '\u007f' || char === '\b') value = value.slice(0, -1);
        else value += char;
      }
    }
    process.stdin.on('data', read);
  });
}

async function main() {
  const { values } = parseArgs({ options: { 'base-url': { type: 'string', default: 'http://127.0.0.1:18080' }, help: { type: 'boolean', short: 'h' } } });
  if (values.help) {
    console.log('Usage: node scripts/trial_post_deploy_check.mjs [--base-url URL]\nCredentials: TRIAL_USERNAME and TRIAL_PASSWORD, or interactive prompts (password hidden).\nChecks: version pinning; retained TRIAL items; D01/D02 duplicates; T01/T03 triage; F01 no heuristic fallback; R01/R8 report tasks, placeholders, rendered values and provenance.');
    return 0;
  }
  const failures = [];
  let token = '';
  let password = '';
  const safe = (value) => {
    let text = String(value);
    for (const secret of [token, password, process.env.CPA_API_KEY, process.env.RDTOOLS_AI__OPENAI__API_KEY]) {
      if (secret) text = text.split(secret).join('[REDACTED]');
    }
    return text;
  };
  const check = (name, passed) => {
    console.log(`${passed ? 'PASS' : 'FAIL'} ${name}`);
    if (!passed) failures.push(name);
  };
  const errorCode = (data) => data?.detail?.code ?? data?.code;
  async function request(method, path, payload) {
    const response = await fetch(values['base-url'] + path, {
      method, redirect: 'error', signal: AbortSignal.timeout(120000),
      headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: payload === undefined ? undefined : JSON.stringify(payload),
    });
    let data;
    try { data = await response.json(); } catch (error) { if (response.status >= 400) data = {}; else throw error; }
    return [response.status, data];
  }
  const head = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: fileURLToPath(new URL('../', import.meta.url)), encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
  for (const path of ['/health/version', '/version.json']) {
    const [status, data] = await request('GET', path);
    check(`version ${path}`, status === 200 && data.commit === head);
  }
  let username = process.env.TRIAL_USERNAME || await prompt('Trial username: ');
  password = process.env.TRIAL_PASSWORD || await prompt('Trial password: ', true);
  if (username.startsWith('username=')) username = username.slice('username='.length);
  if (password.startsWith('password=')) password = password.slice('password='.length);
  let [status, data] = await request('POST', '/api/v1/auth/login', { username, password });
  if (status !== 200) { check('authentication', false); return 1; }
  token = data.access_token;
  let projects;
  [status, projects] = await request('GET', '/api/v1/projects');
  if (!Array.isArray(projects)) projects = projects.items ?? projects.data ?? [];
  const project = projects.find((entry) => entry.key === 'TRIAL');
  if (!project) throw new Error('TRIAL project is missing');
  const projectID = project.id;
  let items;
  [status, items] = await request('GET', `/api/v1/work-items?project_id=${projectID}&limit=200`);
  if (!Array.isArray(items)) items = items.items ?? items.data ?? [];
  const retained = new Set(items.map((entry) => entry.key));
  check('TRIAL-1 through TRIAL-7 retained', Array.from({ length: 7 }, (_, index) => `TRIAL-${index + 1}`).every((key) => retained.has(key)));
  const item = items.find((entry) => entry.key === 'TRIAL-1');
  if (!item) throw new Error('TRIAL-1 item is missing');

  [status, data] = await request('POST', '/api/v1/ai/detect-duplicates', {});
  check('D01 explicit invalid-request error', status === 422 && nonempty(data.detail));
  [status, data] = await request('POST', '/api/v1/ai/detect-duplicates', { project_id: projectID, text: item.title, current_work_item_id: item.id });
  check('D02 current item excluded', status === 200 && !JSON.stringify(data.data ?? {}).includes(item.id));

  [status, data] = await request('POST', `/api/v1/work-items/${item.id}/ai/triage-drafts`, {});
  const suggestions = data.payload?.suggestions ?? {};
  check('T01 six triage fields', status === 200 && ['owner_id', 'type', 'priority', 'component_id', 'label_ids', 'parent_id'].every((field) => Object.hasOwn(suggestions, field)));
  const draftID = data.id;
  const revision = data.revision;
  const options = data.payload?.options ?? {};
  const recommendations = data.payload?.recommendations ?? [];
  if (status === 200 && draftID && recommendations.length > 0) {
    const ownerID = recommendations[0].user_id || recommendations[0].value || recommendations[0].id;
    [status, data] = await request('PUT', `/api/v1/work-items/ai-drafts/${draftID}/triage`, { expected_revision: revision, owner_id: ownerID });
    check('T03 adopt only the owner field', status === 200 && data.payload?.suggestions?.owner_id?.value === ownerID);
    if (!options.components?.length) {
      [status, data] = await request('PUT', `/api/v1/work-items/ai-drafts/${draftID}/triage`, { expected_revision: data.revision ?? revision, component_id: '00000000-0000-0000-0000-000000000001' });
      check('T03 field without candidates refused explicitly', status === 422 && JSON.stringify(data.detail).includes('组件'));
    }
  } else check('T03 adopt only the owner field', false);

  [status, data] = await request('POST', '/api/v1/work-items/intake/drafts', { project_id: projectID, raw_text: 'TRIAL 部署后检查：为导出功能增加权限校验，并补充审计日志。' });
  if (status < 400) check('F01 no heuristic fallback in a successful draft', data.payload?.po_mode !== 'heuristic' && data.payload?.degraded !== true);
  else check('F01 failure returns an explicit error code', [502, 503, 504].includes(status) && Boolean(errorCode(data)));

  const today = new Date().toISOString().slice(0, 10);
  [status, data] = await request('POST', '/api/v1/ai/project-reports/drafts', { project_id: projectID, report_type: 'daily', date_from: today, date_to: today });
  let narrative = {};
  let management = {};
  const taskID = data?.task_id;
  if (status === 202 && taskID) {
    let state, reportID, errorText;
    const deadline = performance.now() + 200000;
    while (performance.now() < deadline) {
      [status, data] = await request('GET', `/api/v1/ai/project-reports/drafts/tasks/${taskID}?project_id=${projectID}`);
      state = data?.status;
      if (state === 'succeeded') { reportID = data.draft_id; break; }
      if (['failed', 'cancelled'].includes(state)) { errorText = `${data.error_code}: ${typeof data.error_detail === 'string' ? data.error_detail : JSON.stringify(data.error_detail)}`; break; }
      await new Promise((accept) => setTimeout(accept, 3000));
    }
    if (reportID) {
      let drafts;
      [status, drafts] = await request('GET', `/api/v1/ai/project-reports/drafts?project_id=${projectID}`);
      narrative = drafts.find((entry) => entry.id === reportID)?.payload?.narrative ?? {};
      [status, management] = await request('GET', `/api/v1/reports/projects/${projectID}/management?date_from=${today}&date_to=${today}`);
    } else if (!errorText) errorText = 'task status polling timed out';
    if (errorText) { check('R01 report task reaches a terminal state', false); console.log(`     R01 task failure: ${safe(errorText)}`); narrative = {}; }
    else check('R01 report task reaches a terminal state', state === 'succeeded');
  } else if (status >= 400) {
    const passed = [403, 422, 502, 503].includes(status) && Boolean(errorCode(data));
    check('R01 enqueue returns 202 or an explicit error', passed);
    if (!passed) console.log(`     R01 enqueue error: ${safe(errorCode(data))}`);
  } else check('R01 enqueue returns 202 task id', false);
  if (Object.keys(narrative).length > 0) {
    const prose = texts(narrative);
    check('R01 report narrative keeps numbers in placeholders', !prose.some((value) => digits.test(value.replace(placeholder, ' '))));
    const keys = keysIn(prose);
    check('R01 placeholders come from known metric families', keys.size > 0 && [...keys].every((key) => ['metrics', 'period'].includes(key.split('.')[0])));
    if (management && Object.keys(management).length > 0) check('R01 every placeholder resolves from the management report', [...keys].filter((key) => key.startsWith('metrics.')).every((key) => resolve(management, key.slice('metrics.'.length)) != null));
    else check('R01 management report reachable for placeholder provenance', false);
    check('R01 rendered narrative replaces every placeholder', keysIn(texts(narrative.rendered ?? {})).size === 0);
    check('R01 every rendered number names its source metric', [...keys].every((key) => narrative.placeholders?.[key]?.source));
  }
  return failures.length > 0 ? 1 : 0;
}

try { process.exitCode = await main(); }
catch (error) { console.error(`FAIL check could not complete: ${error?.name ?? 'Error'}`); process.exitCode = 1; }
