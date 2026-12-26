import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';

// Guards the registration fix for the three workflows that GitHub never
// registered (CD, Merge when green, Warm build caches) and the boundaries that
// fix must not move: a push that exists only to register a workflow deploys,
// merges and warms nothing, no permission was added, the merge guard still
// waits for every check, and the release and privacy guards keep their shape.

const root = process.cwd();
const workflowsDir = path.join(root, '.github', 'workflows');
const read = (name) => fs.readFileSync(path.join(workflowsDir, name), 'utf8');

function jobBlock(yaml, job) {
  const lines = yaml.split(/\r?\n/);
  const start = lines.findIndex((line) => new RegExp('^  ' + job + ':\\s*$').test(line));
  assert.notEqual(start, -1, 'job ' + job + ' must exist');
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i += 1) {
    if (/^  [A-Za-z0-9_-]+:/.test(lines[i])) { end = i; break; }
  }
  return lines.slice(start, end).join('\n');
}

const REGISTRATION = [
  {
    file: 'cd.yml',
    job: 'deploy',
    refusal: [
      /github\.event_name == 'workflow_dispatch'/,
      /github\.event_name == 'workflow_call'/,
      /github\.event_name == 'workflow_run' && github\.event\.workflow_run\.conclusion == 'success'/,
    ],
  },
  {
    file: 'merge-when-green.yml',
    job: 'merge',
    refusal: [/github\.event_name == 'issue_comment'/, /github\.event\.comment\.user\.login == github\.repository_owner/],
  },
  {
    file: 'warm-caches.yml',
    job: 'go',
    refusal: [/github\.event_name != 'push'/],
  },
];

test('each unregistered workflow carries a push trigger scoped to its own file', () => {
  for (const { file } of REGISTRATION) {
    const yaml = read(file);
    const match = /^  push:\n((?:    [^\n]*\n)*?)(?=^  [a-z_]+:|^[a-z])/m.exec(yaml);
    assert.ok(match, file + ' must declare a push trigger so GitHub registers it');
    const paths = [...match[1].matchAll(/^      - '([^']+)'$/gm)].map((m) => m[1]);
    assert.deepEqual(paths, ['.github/workflows/' + file], file + ' push trigger must only fire for its own file');
    assert.ok(!/^    branches:/m.test(match[1]), file + ' push trigger must not name branches');
  }
});

test('the registration push trigger can never deploy, merge or warm anything', () => {
  for (const { file, job, refusal } of REGISTRATION) {
    const block = jobBlock(read(file), job);
    assert.match(block, /^    if:/m, file + ' ' + job + ' must gate the event');
    const condition = block.split(/\r?\n/).find((line) => /^    if:/.test(line));
    assert.ok(condition, file + ' ' + job + ' has no if condition');
    for (const pattern of refusal) {
      assert.match(block, pattern, file + ' ' + job + ' must keep its event refusal');
    }
  }
  // The warm-caches frontend job also refuses the registration push.
  const warm = read('warm-caches.yml');
  assert.match(jobBlock(warm, 'frontend'), /^    if: github\.event_name != 'push'$/m);
  assert.match(jobBlock(warm, 'benchmark'), /^    if: github\.event_name == 'workflow_dispatch' && inputs\.benchmark$/m);
  // The CD push trigger cannot reach the deploy job through any other event
  // branch: only dispatch, call and a green workflow_run are accepted.
  const cd = jobBlock(read('cd.yml'), 'deploy');
  assert.ok(!/event_name == 'push'/.test(cd), 'CD must refuse the push event explicitly');
  assert.ok(!/always\(\)/.test(cd), 'the CD deploy job must not run unconditionally');
});

test('the registration fix adds no deployment permission and no unsafe auto-merge', () => {
  const cd = read('cd.yml');
  const cdPerms = [...cd.matchAll(/^\s+(contents|packages|id-token|actions|deployments|pages|pull-requests):\s*(\w+)$/gm)]
    .map((m) => m[1] + ':' + m[2]);
  assert.deepEqual([...new Set(cdPerms)].sort(), ['contents:read', 'packages:read'], 'CD keeps its read-only permissions');
  assert.ok(!/write-all|gh pr merge|--admin/.test(cd), 'CD must not merge, bypass checks or request write-all');
  // Workflow-level env holds no secrets context: an invalid workflow is never registered.
  const cdEnv = cd.split(/^env:\n/m)[1].split(/^jobs:/m)[0];
  assert.ok(!/secrets\./.test(cdEnv), 'CD workflow-level env must not use the secrets context');

  const merge = read('merge-when-green.yml');
  const mergePerms = [...merge.matchAll(/^\s+(contents|packages|id-token|actions|deployments|pages|pull-requests|checks):\s*(\w+)$/gm)]
    .map((m) => m[1] + ':' + m[2]);
  assert.deepEqual([...new Set(mergePerms)].sort(),
    ['actions:write', 'checks:read', 'contents:read', 'contents:write', 'pull-requests:write'],
    'the merge guard keeps exactly its own permissions');
  assert.ok(!/--admin|gh pr merge[^\n]*--auto/.test(merge), 'the merge guard must not bypass checks or auto-merge');
  assert.ok(!/\/merge[^\n]*github\.token/.test(merge), 'no token-based bypass of the owner comment');
  // It still waits for every check before merging, and merges only the owner's exact command.
  assert.match(merge, /gh pr checks "\$PR" --watch --interval 15/);
  assert.match(merge, /tr -d '\[:space:\]'\)" != "\/merge"/);
  // No new secret was introduced beyond the documented optional MERGE_TOKEN.
  assert.deepEqual([...new Set([...merge.matchAll(/secrets\.([A-Z_]+)/g)].map((m) => m[1]))].sort(), ['MERGE_TOKEN']);
});

test('the release and privacy guards keep their boundaries after the change', () => {
  const release = read('release.yml');
  assert.ok(!/^  push:\n(?:    [^\n]*\n)*    branches:/m.test(release), 'Release must not run on branch pushes');
  assert.match(release, /^  push:\n    tags:\n      - "v\[0-9\]\*\.\[0-9\]\*\.\[0-9\]\*"$/m, 'Release stays tag-gated');
  assert.ok(!/cd\.yml|DEPLOY_WEBHOOK|workflow_run(?![s_])|gh pr merge/.test(release), 'Release never deploys or merges');
  for (const file of fs.readdirSync(workflowsDir).filter((name) => /\.ya?ml$/.test(name))) {
    const yaml = read(file);
    assert.ok(!/pull_request_target|pull_request_target/.test(yaml), file + ' must not use pull_request_target');
    assert.ok(!/^\s*push:\n(?:\s+paths:\n(?:\s+- [^\n]+\n)+)?\s*branches:\s*\[?\s*master/m.test(yaml) || file === 'ci.yml' || file === 'dependency-review.yml' || file === 'pages.yml' || file === 'container-images.yml',
      file + ' must not add an unexpected default-branch push trigger');
  }
  // Every build-push step still disables provenance and the build record.
  for (const file of fs.readdirSync(workflowsDir).filter((name) => /\.ya?ml$/.test(name))) {
    const yaml = read(file);
    if (!/docker\/build-push-action@/.test(yaml)) continue;
    assert.ok(!/provenance: (?!false)\w/.test(yaml), file + ' must keep provenance disabled');
  }
});
