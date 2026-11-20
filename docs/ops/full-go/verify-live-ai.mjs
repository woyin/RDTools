// Run from the repository: node --env-file=.env docs/ops/full-go/verify-live-ai.mjs
// Creates an isolated stack from the real root compose file and always removes it.
// Credentials remain in process/container environments; no env file is written.
import { execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';

class VerificationFailure extends Error {}
const check = (condition, message) => { if (!condition) throw new VerificationFailure(message); };
const pass = (message) => console.log(`PASS ${message}`);
const root = fileURLToPath(new URL('../../../', import.meta.url));
const projectName = `rdtools-live-ai-${randomBytes(6).toString('hex')}`;
let phase = 'configuration';
let started = false;
let failed = false;
let childEnv;
let token = '';
let session = '';
let base;
const composeArgs = ['compose', '--env-file', '/dev/null', '--project-name', projectName, '-f', 'compose.yaml'];

function docker(args, options = {}) {
  try {
    return execFileSync('docker', args, {
      cwd: root, env: childEnv, encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'],
      timeout: 180000, maxBuffer: 4 * 1024 * 1024, ...options,
    });
  } catch {
    // Never print child stdout/stderr: provider errors can contain credentials.
    throw new VerificationFailure(`${phase}: Docker command failed or timed out; output withheld`);
  }
}
const compose = (...args) => docker([...composeArgs, ...args]);
function uuid(value) {
  check(typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value), `${phase}: invalid resource UUID`);
  return value;
}
function sql(query) {
  return compose('exec', '-T', 'postgres', 'psql', '-U', 'rdtools', '-d', 'rdtools', '-v', 'ON_ERROR_STOP=1', '-At', '-c', query).trim();
}
async function request(method, path, body, expected = 200, extra = {}) {
  const response = await fetch(base + path, {
    method, redirect: 'error', signal: AbortSignal.timeout(150000),
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...extra },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  check(response.status === expected, `${phase}: ${method} ${path} returned HTTP ${response.status}; expected ${expected}; response withheld`);
  return response;
}
const json = async (...args) => (await request(...args)).json();
async function rpc(id, method, params) {
  const response = await request('POST', '/mcp', { jsonrpc: '2.0', id, method, params }, 200, {
    Accept: 'application/json, text/event-stream', ...(session ? { 'Mcp-Session-Id': session } : {}),
  });
  session = response.headers.get('mcp-session-id') ?? session;
  const envelope = await response.json();
  check(!envelope.error && envelope.result, `${phase}: MCP JSON-RPC error; response withheld`);
  return envelope.result;
}
function configuredValue(name, aliases = []) {
  return [name, ...aliases].map((key) => process.env[key]?.trim()).find(Boolean);
}

try {
  const key = configuredValue('RDTOOLS_AI__OPENAI__API_KEY', ['RDTOOLS_AI__PROVIDERS__OPENAI__API_KEY', 'CPA_API_KEY']);
  const endpoint = configuredValue('RDTOOLS_AI__OPENAI__API_BASE', ['RDTOOLS_AI__PROVIDERS__OPENAI__API_BASE', 'CPA_BASE_URL']);
  const models = configuredValue('RDTOOLS_AI__OPENAI__MODEL', ['RDTOOLS_AI__PROVIDERS__OPENAI__MODEL', 'CPA_MODELS']);
  check(key && endpoint && models, 'configuration: OpenAI-compatible API key, base URL and model are required (canonical variables or CPA_API_KEY/CPA_BASE_URL/CPA_MODELS)');
  const model = models.startsWith('[') ? JSON.parse(models)[0] : models.split(',')[0].trim();
  check(typeof model === 'string' && model.trim(), 'configuration: first configured model must be a nonempty string');
  const apiURL = new URL(endpoint);
  check(['https:', 'http:'].includes(apiURL.protocol), 'configuration: endpoint must use HTTP or HTTPS');
  const port = Number(process.env.RDTOOLS_LIVE_PORT ?? '18881');
  check(Number.isInteger(port) && port >= 1024 && port <= 65535, 'configuration: RDTOOLS_LIVE_PORT must be an unprivileged TCP port');
  base = `http://127.0.0.1:${port}`;
  const password = `LivePass!${randomBytes(12).toString('hex')}`;
  const jwtSecret = randomBytes(32).toString('hex');
  childEnv = {
    ...process.env, COMPOSE_PROJECT_NAME: projectName,
    POSTGRES_USER: 'rdtools', POSTGRES_DB: 'rdtools', POSTGRES_PASSWORD: randomBytes(24).toString('hex'),
    JWT_SECRET: jwtSecret, RDTOOLS_JWT_SECRET: jwtSecret,
    RDTOOLS_IMAGE: process.env.RDTOOLS_IMAGE ?? 'rdtools-go:verify', RDTOOLS_PORT: String(port),
    RDTOOLS_BUILD_COMMIT: 'live-ai-verification', RDTOOLS_AI__DEFAULT_PROVIDER: 'openai',
    RDTOOLS_AI__OPENAI__API_BASE: endpoint, RDTOOLS_AI__OPENAI__API_KEY: key, RDTOOLS_AI__OPENAI__MODEL: model.trim(),
  };
  phase = 'isolated compose startup';
  started = true; // A failed up can still create resources; finally must clean them.
  compose('up', '-d', '--no-build', '--wait', '--wait-timeout', '120', 'backend');
  pass('isolated root compose API started');
  compose('exec', '-T', 'backend', '/bin/sh', '-ec', 'for name in python python3 uv alembic; do if command -v "$name"; then exit 1; fi; done');
  pass('runtime contains no Python');
  phase = 'live provider status';
  const status = await json('GET', '/api/v1/ai/status');
  check(status.configured === true && status.stub_responses === false && status.provider === 'openai' && status.model === model.trim(), 'live provider status: expected configured OpenAI-compatible provider with stub disabled and requested model');
  pass('provider configured with stub disabled');

  phase = 'administrator bootstrap';
  docker([...composeArgs, 'exec', '-T', 'backend', 'rdtools-admin', 'create-admin', '--username', 'live-admin', '--email', 'live-admin@example.test'], { input: `${password}\n${password}\n` });
  token = (await json('POST', '/api/v1/auth/login', { username: 'live-admin', password })).access_token;
  check(typeof token === 'string' && token.length > 0, 'administrator bootstrap: login did not return a token');
  const me = await json('GET', '/api/v1/auth/me');
  phase = 'project and requirement setup';
  const project = await json('POST', '/api/v1/projects', { name: 'Live model verification', key: 'LIVEAI' }, 201);
  const item = await json('POST', '/api/v1/work-items', {
    project_id: uuid(project.id), title: '为项目成员提供事项导出', type: 'task', owner_id: uuid(me.id), story_points: 1,
    description: '项目成员需要导出本项目事项。导出字段、格式、权限规则和可接受的响应时间尚待明确。请基于这些缺口提出可审阅建议，不编造已确认事实。',
    acceptance_criteria: '导出只能包含调用者有权查看的事项。需要明确失败条件和可测试的性能目标。',
  }, 201);

  phase = 'live refinement draft';
  const draft = await json('POST', `/api/v1/work-items/${uuid(item.id)}/ai/refinement-drafts`, {});
  check(draft.generation_mode === 'llm' && draft.generation_model === model.trim(), 'live refinement draft: generation is not the configured live model');
  const suggestions = draft.payload?.suggestions;
  check(suggestions && Object.values(suggestions).some((entry) => typeof entry?.value === 'string' ? entry.value.trim().length > 0 : Array.isArray(entry?.value) && entry.value.some((value) => typeof value === 'string' && value.trim())), 'live refinement draft: no nonempty field suggestions');
  const usage = JSON.parse(sql(`SELECT json_build_object('records',count(*),'tokens',coalesce(sum(total_tokens),0)) FROM ai_usage_records WHERE draft_id='${uuid(draft.id)}'::uuid AND project_id='${uuid(project.id)}'::uuid AND outcome_status='success'`));
  check(Number(usage.records) > 0 && Number(usage.tokens) > 0, 'live refinement draft: successful usage with positive tokens was not persisted');
  check(sql(`SELECT count(*) FROM ai_drafts WHERE id='${uuid(draft.id)}'::uuid AND generation_mode='llm'`) === '1', 'live refinement draft: live draft was not persisted');
  pass('real refinement suggestions, live draft and positive token usage persisted');

  phase = 'task book and human evidence';
  const book = await request('GET', `/api/v1/work-items/${uuid(item.id)}/task-book?revision=${item.revision}`);
  check((await book.text()).includes(item.title), 'task book: requirement title missing');
  const evidenceBody = { expected_revision: item.revision, kind: 'human_conclusion', verdict: 'pass', note: 'Live container smoke verified draft generation and database usage; requirement adoption remains a separate human decision.' };
  const evidence = await json('POST', `/api/v1/work-items/${uuid(item.id)}/acceptance-evidence`, evidenceBody, 201);
  const replay = await json('POST', `/api/v1/work-items/${uuid(item.id)}/acceptance-evidence`, evidenceBody, 200);
  check(uuid(evidence.id) === replay.id, 'human evidence: idempotent replay changed evidence ID');
  pass('task book and human verification evidence replay');

  phase = 'live schedule suggestion';
  const schedule = await json('POST', '/api/v1/ai/suggest-schedule', { project_id: uuid(project.id), capacity_story_points: 5 });
  check(Array.isArray(schedule.suggestion?.assignments) && schedule.suggestion.assignments.some((entry) => entry.item_id === item.id), 'live schedule suggestion: no assignment for the real candidate item');
  check(sql(`SELECT count(*) FROM ai_schedule_suggestions WHERE id='${uuid(schedule.suggestion_id)}'::uuid AND suggestion::jsonb->'generation'->>'mode'='llm'`) === '1', 'live schedule suggestion: live result not persisted');
  check(Number(sql(`SELECT count(*) FROM ai_usage_records WHERE project_id='${uuid(project.id)}'::uuid AND task_type='schedule' AND outcome_status='success' AND total_tokens>0`)) > 0, 'live schedule suggestion: positive token usage not persisted');
  pass('real schedule suggestion and usage persisted');

  phase = 'MCP live requirement analysis';
  await rpc(1, 'initialize', { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'live-ai-verification', version: '1' } });
  check(session, 'MCP initialize: no HTTP session');
  const result = await rpc(2, 'tools/call', { name: 'ai_analyze_requirement', arguments: { text: item.description } });
  check(result.isError !== true, 'MCP live requirement analysis: tool returned an error; response withheld');
  const analysis = JSON.parse((result.content ?? []).filter((part) => part.type === 'text').map((part) => part.text).join('\n'));
  check(analysis && typeof analysis === 'object' && !Array.isArray(analysis) && Object.keys(analysis).length > 0 && (Object.keys(analysis.scores ?? {}).length > 0 || analysis.issues?.length > 0 || Number.isFinite(analysis.overall_score)), 'MCP live requirement analysis: no structured analysis');
  pass('MCP HTTP ai_analyze_requirement returned real structured analysis');
  console.log('All live-model Python-free container checks passed.');
} catch (error) {
  failed = true;
  console.error(error instanceof VerificationFailure ? `FAIL ${error.message}` : `FAIL ${phase}: network, timeout, or response validation failed; details withheld`);
} finally {
  if (started) {
    phase = 'isolated compose cleanup';
    try {
      compose('down', '-v', '--remove-orphans');
      for (const resource of ['ps', 'volume', 'network']) {
        const args = resource === 'ps' ? ['ps', '-aq'] : [resource, 'ls', '-q'];
        check(docker([...args, '--filter', `label=com.docker.compose.project=${projectName}`]).trim() === '', 'isolated compose cleanup: resources remain');
      }
      pass('isolated containers, volumes and networks removed');
    } catch (error) {
      failed = true;
      console.error(error instanceof VerificationFailure ? `FAIL ${error.message}` : 'FAIL isolated compose cleanup; details withheld');
    }
  }
  process.exitCode = failed ? 1 : 0;
}
