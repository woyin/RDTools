import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { assertMigrationStatus, loadGraph } from './migration-expectations.mjs';

const composeArgs = ['compose', ...(process.env.RDTOOLS_VERIFY_ENV_FILE ? ['--env-file',process.env.RDTOOLS_VERIFY_ENV_FILE] : [])];
const compose = (...args) => execFileSync('docker', [...composeArgs, ...args], {encoding:'utf8', stdio:['pipe','pipe','pipe']});
const base = `http://127.0.0.1:${process.env.RDTOOLS_PORT ?? '18880'}`;
const password = process.env.RDTOOLS_VERIFY_PASSWORD;
assert(password, 'RDTOOLS_VERIFY_PASSWORD is required');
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
const version=await json('GET','/health/version');assert.equal(version.commit,process.env.RDTOOLS_BUILD_COMMIT ?? 'unknown');pass('build commit version endpoint');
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
