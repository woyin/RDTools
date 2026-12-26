// Acceptance journey for the container image.
//
// Usage:
//   RDTOOLS_VERIFY_ENV_FILE=/path/compose.env \
//   RDTOOLS_VERIFY_PASSWORD=... \
//   node docs/ops/full-go/verify-compose.mjs
//
// Optional expected version / commit (flags override environment):
//   --expected-version <version>   | RDTOOLS_VERIFY_EXPECTED_VERSION
//   --expected-commit <full-sha>   | RDTOOLS_VERIFY_EXPECTED_COMMIT
//
// Expected commit falls back to RDTOOLS_BUILD_COMMIT, then "unknown", so the
// existing invocation keeps working. Expected version is optional; when it is
// supplied the journey also requires /health and /version.json to report it.
// The API contract version (openapi.info.version) is checked separately and is
// never assumed to equal the application version.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { assertMigrationStatus, loadGraph } from './migration-expectations.mjs';

export function resolveVersionExpectations(argv = process.argv.slice(2), env = process.env) {
  let expectedVersion = env.RDTOOLS_VERIFY_EXPECTED_VERSION ?? '';
  let expectedCommit = env.RDTOOLS_VERIFY_EXPECTED_COMMIT ?? '';
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    const separator = arg.indexOf('=');
    const flag = separator === -1 ? arg : arg.slice(0, separator);
    if (flag !== '--expected-version' && flag !== '--expected-commit') assert.fail(`unknown argument ${arg}`);
    const value = separator === -1 ? argv[++index] : arg.slice(separator + 1);
    assert(value && !value.startsWith('--'), `${flag} requires a value`);
    if (flag === '--expected-version') expectedVersion = value;
    else expectedCommit = value;
  }
  expectedVersion = expectedVersion.trim();
  expectedCommit = (expectedCommit || env.RDTOOLS_BUILD_COMMIT || 'unknown').trim();
  return { expectedVersion, expectedCommit };
}

export function assertVersionSurface({ health, healthVersion, versionJson, openapi }, { expectedVersion, expectedCommit }) {
  assert.equal(typeof health.status, 'string', '/health status');
  assert.ok(health.status.length > 0, '/health status is empty');
  assert.equal(typeof health.uptime_seconds, 'number', '/health uptime_seconds');
  assert.ok(health.components && typeof health.components === 'object' && !Array.isArray(health.components), '/health components');
  assert.equal(typeof health.timestamp, 'string', '/health timestamp');
  assert.equal(typeof health.version, 'string', '/health version');
  assert.ok(health.version.length > 0, '/health version is empty');
  assert.equal(typeof healthVersion.commit, 'string', '/health/version commit');
  assert.equal(healthVersion.commit, expectedCommit, `/health/version commit ${healthVersion.commit} != ${expectedCommit}`);
  assert.equal(typeof versionJson.commit, 'string', '/version.json commit');
  assert.equal(versionJson.commit, expectedCommit, `/version.json commit ${versionJson.commit} != ${expectedCommit}`);
  assert.ok(openapi.openapi?.startsWith('3.'), 'OpenAPI version');
  assert.equal(typeof openapi.info?.version, 'string', 'OpenAPI contract version');
  assert.ok(openapi.info.version.length > 0, 'OpenAPI contract version is empty');
  assert.ok(openapi.paths && Object.keys(openapi.paths).length > 0, 'OpenAPI paths');
  if (expectedVersion) {
    assert.equal(health.version, expectedVersion, `/health version ${health.version} != ${expectedVersion}`);
    assert.equal(typeof versionJson.version, 'string', '/version.json must expose version when an expected version is set');
    assert.equal(versionJson.version, expectedVersion, `/version.json version ${versionJson.version} != ${expectedVersion}`);
  }
}

async function main() {
  const composeArgs = ['compose', ...(process.env.RDTOOLS_VERIFY_ENV_FILE ? ['--env-file',process.env.RDTOOLS_VERIFY_ENV_FILE] : [])];
  const compose = (...args) => execFileSync('docker', [...composeArgs, ...args], {encoding:'utf8', stdio:['pipe','pipe','pipe']});
  const base = `http://127.0.0.1:${process.env.RDTOOLS_PORT ?? '18880'}`;
  const password = process.env.RDTOOLS_VERIFY_PASSWORD;
  assert(password, 'RDTOOLS_VERIFY_PASSWORD is required');
  const expectations = resolveVersionExpectations(process.argv.slice(2), process.env);
  let token = '';
  let session = '';
  async function request(method, path, body, status=200, extra={}) {
    const response = await fetch(base+path, {method, redirect:'error', headers:{...(token?{Authorization:`Bearer ${token}`} : {}), ...(body!==undefined?{'Content-Type':'application/json'}:{}), ...extra}, body:body===undefined?undefined:JSON.stringify(body), signal:AbortSignal.timeout(15000)});
    assert.equal(response.status,status,`${method} ${path}`);
    return response;
  }
  const json = async (method,path,body,status=200) => (await request(method,path,body,status)).json();
  function pass(message) { console.log(`PASS ${message}`); }
  const migration = JSON.parse(compose('logs','--no-log-prefix','migrate').trim().split('\n').find(line=>line.startsWith('{')));
  const graph = loadGraph();
  const applied = assertMigrationStatus(migration, graph);
  pass(`empty database -> Go ${applied.count}-revision migration head ${applied.heads.join(',')}`);
  compose('exec','-T','backend','rdtools-server','readiness');pass('native Go readiness probe');
  const openapi=await json('GET','/openapi.json');assert(openapi.openapi.startsWith('3.'));assert(Object.keys(openapi.paths).length>0);pass('Go OpenAPI document through real frontend/API router');
  const home=await request('GET','/');assert((await home.text()).includes('<html'));pass('built frontend homepage');
  const health=await json('GET','/health');
  const version=await json('GET','/health/version');
  const versionJson=await json('GET','/version.json');
  assertVersionSurface({health, healthVersion:version, versionJson, openapi}, expectations);
  pass(`version surface: /health ${health.version}, commit ${version.commit}, /version.json commit ${versionJson.commit}${expectations.expectedVersion?`, contract version ${openapi.info.version}`:''}`);
  const metrics=await request('GET','/metrics');assert(metrics.headers.get('content-type').includes('version=0.0.4'));assert((await metrics.text()).includes('process_uptime_seconds'));pass('Prometheus metrics');
  execFileSync('docker',[...composeArgs,'exec','-T','backend','rdtools-admin','create-admin','--username','verify-admin','--email','verify-admin@example.test'],{encoding:'utf8',input:password+'\n'+password+'\n',stdio:['pipe','pipe','pipe']});
  pass('Go administrator bootstrap');
  token=(await json('POST','/api/v1/auth/login',{username:'verify-admin',password})).access_token;assert(token);pass('administrator login');
  const project=await json('POST','/api/v1/projects',{name:'No Python acceptance',key:'NOPYS'},201);assert(project.id);pass('create project');
  const item=await json('POST','/api/v1/work-items',{project_id:project.id,title:'No Python acceptance item',type:'task',description:'Container journey',acceptance_criteria:'Evidence is persisted'},201);assert(item.id);pass('create work item');
  const book=await request('GET',`/api/v1/work-items/${item.id}/task-book?revision=${item.revision}`);assert((await book.text()).includes(item.title));pass('task book export');
  const evidenceBody={expected_revision:item.revision,kind:'human_conclusion',verdict:'pass',note:'Verified using the Python-free deployment'};
  const evidence=await json('POST',`/api/v1/work-items/${item.id}/acceptance-evidence`,evidenceBody,201);assert(evidence.id);
  const replay=await json('POST',`/api/v1/work-items/${item.id}/acceptance-evidence`,evidenceBody,200);assert.equal(replay.id,evidence.id);pass('acceptance evidence persisted and idempotent replay');
  const aiStatus=await json('GET','/api/v1/ai/status');assert(aiStatus&&typeof aiStatus==='object');pass('AI status');
  async function rpc(id,method,params){const response=await request('POST','/mcp',{jsonrpc:'2.0',id,method,params},200,{Accept:'application/json, text/event-stream',...(session?{'Mcp-Session-Id':session}:{})});session=response.headers.get('mcp-session-id')??session;return response.json();}
  const initialized=await rpc(1,'initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'no-python-acceptance',version:'1'}});assert(initialized.result);assert(session);const discovery=await rpc(2,'tools/list',{});assert.equal(discovery.result.tools.length,103);pass('MCP HTTP session and 103-tool discovery');
  const deadline=Date.now()+75000;let succeeded=false;
  while(Date.now()<deadline){const count=compose('exec','-T','postgres','psql','-U',process.env.POSTGRES_USER??'rdtools','-d',process.env.POSTGRES_DB??'rdtools','-At','-c',"SELECT count(*) FROM execution_jobs WHERE project_id='"+project.id+"'::uuid AND status='succeeded' AND payload->>'kind'='daily_snapshot'").trim();if(Number(count)>0){succeeded=true;break};await new Promise(resolve=>setTimeout(resolve,1000));}
  assert(succeeded,'scheduler/worker did not commit daily snapshot');pass('scheduler intent and worker database completion');
  console.log('All Python-free compose acceptance checks passed.');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
