import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import {
  CI_JOBS,
  classifyCiExpectations,
  evaluateCiRequired,
  evaluateDependencyRequired,
} from './required-check.mjs';

// Guards the single stable aggregate check of ci.yml and dependency-review.yml:
// the classification of every pull request shape (docs-only, one-sided,
// dependency, fork, push, manual), the fail-closed behaviour on failure,
// cancellation and unexpected skips, and the workflow structure that makes the
// aggregate run on every event. No YAML dependency: the workflows are read as
// text, like the other workflow guards.

const root = process.cwd();
const ciPath = path.join(root, '.github', 'workflows', 'ci.yml');
const depPath = path.join(root, '.github', 'workflows', 'dependency-review.yml');
const ci = fs.readFileSync(ciPath, 'utf8');
const dep = fs.readFileSync(depPath, 'utf8');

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

function needsOf(block) {
  const inline = /^    needs:\s*\[([^\]]+)\]\s*$/m.exec(block);
  if (inline) return inline[1].split(',').map((name) => name.trim()).filter(Boolean).sort();
  const listed = /^    needs:\n((?:      - [A-Za-z0-9_-]+\n)+)/m.exec(block);
  assert.ok(listed, 'the aggregate must declare needs as a list');
  return listed[1].split('\n').map((line) => line.replace(/^\s*-\s*/, '').trim()).filter(Boolean).sort();
}

// Builds the needs context the way toJSON(needs) exposes it: every needed job
// has a result, and the change detection job also carries its outputs.
function needs(results, outputs = { go: 'true', frontend: 'true', focus: '[]' }) {
  return Object.fromEntries(
    Object.entries(results).map(([job, result]) => [
      job,
      job === 'changes' ? { result, outputs } : { result },
    ]),
  );
}

const ALL_SUCCESS = Object.fromEntries(CI_JOBS.map((job) => [job, 'success']));

function scenario(event, outputs, overrides = {}) {
  const base = { ...ALL_SUCCESS, ...overrides };
  return evaluateCiRequired({ event, needs: needs(base, outputs) });
}

function assertOk(result, label) {
  assert.equal(result.ok, true, label + ': ' + result.problems.join('; '));
  assert.deepEqual(result.problems, [], label);
}

function assertBlocked(result, label, fragment) {
  assert.equal(result.ok, false, label + ' must be blocked');
  assert.ok(
    result.problems.some((problem) => problem.includes(fragment)),
    label + ': expected a problem containing ' + JSON.stringify(fragment) + ', got ' + JSON.stringify(result.problems),
  );
}

const both = { go: 'true', frontend: 'true', focus: '[]' };
const frontendOnly = { go: 'false', frontend: 'true', focus: '[]' };
const backendOnly = { go: 'true', frontend: 'false', focus: '[]' };
const docsOnly = { go: 'false', frontend: 'false', focus: '[]' };

test('docs-only pull requests pass with every conditional job skipped', () => {
  const skipped = Object.fromEntries(
    CI_JOBS.filter((job) => !['changes', 'migration-expectations', 'workflow-config'].includes(job))
      .map((job) => [job, 'skipped']),
  );
  assertOk(scenario('pull_request', docsOnly, skipped), 'docs-only');
  const expectation = classifyCiExpectations({ event: 'pull_request', outputs: docsOnly });
  assert.deepEqual(expectation.required.sort(), ['changes', 'migration-expectations', 'workflow-config']);
});

test('one-sided pull requests run only the changed side and still pass', () => {
  assertOk(scenario('pull_request', frontendOnly, {
    'go-static': 'skipped', 'go-test': 'skipped', 'sandbox-docker': 'skipped',
  }), 'frontend-only');
  assertOk(scenario('pull_request', backendOnly, {
    frontend: 'skipped', 'frontend-unit': 'skipped',
  }), 'backend-only');
  // The focused Vitest path skips the image and browser jobs legitimately.
  const focused = { go: 'false', frontend: 'true', focus: '["src/__tests__/a.test.ts"]' };
  assertOk(scenario('pull_request', focused, {
    'go-static': 'skipped', 'go-test': 'skipped', 'sandbox-docker': 'skipped',
    image: 'skipped', e2e: 'skipped',
  }), 'focused test files');
});

test('dependency pull requests and both-side changes run the full suite', () => {
  assertOk(scenario('pull_request', frontendOnly, {
    'go-static': 'skipped', 'go-test': 'skipped', 'sandbox-docker': 'skipped',
  }), 'dependency manifest');
  assertOk(scenario('pull_request', both), 'both sides');
});

test('push and manual runs follow the same conditions', () => {
  // A push always classifies both sides; the delivery image never runs on push.
  assertOk(scenario('push', both, { image: 'skipped' }), 'push');
  assertOk(scenario('workflow_dispatch', both), 'manual dispatch');
  // A push that skips e2e is wrong and must be blocked.
  assertBlocked(scenario('push', both, { image: 'skipped', e2e: 'skipped' }), 'push without e2e', 'e2e');
});

test('failures, cancellations and unexpected skips block the aggregate', () => {
  assertBlocked(scenario('pull_request', docsOnly, { 'workflow-config': 'failure' }), 'constant job failure', 'workflow-config');
  assertBlocked(scenario('pull_request', docsOnly, { 'migration-expectations': 'cancelled' }), 'constant job cancelled', 'migration-expectations');
  assertBlocked(scenario('pull_request', backendOnly, { 'go-test': 'failure' }), 'go failure', 'go-test');
  assertBlocked(scenario('pull_request', frontendOnly, { 'frontend-unit': 'cancelled' }), 'frontend cancelled', 'frontend-unit');
  assertBlocked(scenario('pull_request', both, { 'go-static': 'cancelled' }), 'cancelled job', 'go-static');
  // A job that should have run but was skipped must never be masked.
  assertBlocked(scenario('pull_request', backendOnly, { 'go-test': 'skipped' }), 'masked go test', 'go-test');
  assertBlocked(scenario('pull_request', frontendOnly, { frontend: 'skipped' }), 'masked frontend gates', 'frontend');
  assertBlocked(scenario('pull_request', both, { e2e: 'skipped' }), 'masked e2e', 'e2e');
  assertBlocked(scenario('pull_request', both, { image: 'skipped' }), 'masked image', 'image');
  // Failures on an optional job still block.
  assertBlocked(scenario('pull_request', docsOnly, { e2e: 'failure' }), 'optional job failure', 'e2e');
});

test('change detection failures and unknown classifications fail closed', () => {
  assertBlocked(evaluateCiRequired({ event: 'pull_request', needs: needs({ changes: 'failure' }) }), 'changes failed', 'changes');
  assertBlocked(evaluateCiRequired({ event: 'pull_request', needs: needs({ changes: 'cancelled' }) }), 'changes cancelled', 'changes');
  assertBlocked(evaluateCiRequired({ event: 'pull_request', needs: needs({ changes: 'skipped' }) }), 'changes skipped', 'changes');
  assertBlocked(evaluateCiRequired({ event: 'pull_request', needs: {} }), 'no needs', 'changes');
  assertBlocked(scenario('pull_request', { go: 'maybe', frontend: 'true', focus: '[]' }), 'unknown go flag', 'Go flag');
  assertBlocked(scenario('pull_request', { go: 'false', frontend: 'yes', focus: '[]' }), 'unknown frontend flag', 'frontend flag');
  assertBlocked(scenario('pull_request', { go: 'false', frontend: 'false', focus: 'not-json' }), 'unknown focus', 'focus');
  assertBlocked(scenario('pull_request', { go: 'false', frontend: 'false', focus: '{"a":1}' }), 'non-array focus', 'focus');
  // A missing result for any needed job blocks.
  const missing = needs({ ...ALL_SUCCESS, ...Object.fromEntries(
    CI_JOBS.filter((job) => !['changes', 'migration-expectations', 'workflow-config'].includes(job))
      .map((job) => [job, 'skipped']),
  ) }, docsOnly);
  delete missing['migration-expectations'];
  assertBlocked(evaluateCiRequired({ event: 'pull_request', needs: missing }), 'missing needed job', 'migration-expectations');
});

test('dependency review aggregate requires both jobs on pull requests and the guard on every event', () => {
  assertOk(evaluateDependencyRequired({
    event: 'pull_request',
    needs: { review: { result: 'success' }, config: { result: 'success' } },
  }), 'dependency PR');
  assertBlocked(evaluateDependencyRequired({
    event: 'pull_request',
    needs: { review: { result: 'skipped' }, config: { result: 'success' } },
  }), 'review skipped on pull request', 'review');
  assertBlocked(evaluateDependencyRequired({
    event: 'pull_request',
    needs: { review: { result: 'success' }, config: { result: 'failure' } },
  }), 'config guard failed', 'config');
  assertBlocked(evaluateDependencyRequired({
    event: 'pull_request',
    needs: { review: { result: 'cancelled' }, config: { result: 'cancelled' } },
  }), 'cancelled review', 'review');
  assertOk(evaluateDependencyRequired({
    event: 'push',
    needs: { review: { result: 'skipped' }, config: { result: 'success' } },
  }), 'push without review');
  assertBlocked(evaluateDependencyRequired({
    event: 'push',
    needs: { review: { result: 'skipped' }, config: { result: 'skipped' } },
  }), 'push without config guard', 'config');
});

test('ci.yml declares the aggregate with every job, always() and no masking', () => {
  const block = jobBlock(ci, 'required');
  assert.match(block, /^    name: CI required$/m, 'the aggregate must have the stable context name CI required');
  assert.deepEqual(needsOf(block), [...CI_JOBS].sort(), 'the aggregate must need exactly the CI jobs');
  assert.match(block, /^    if: always\(\)$/m, 'the aggregate must run even when a needed job failed or was cancelled');
  assert.ok(!/^    if: success\(\)$/m.test(block), 'the aggregate must not be gated on success()');
  assert.match(block, /node \.github\/scripts\/required-check\.mjs ci/, 'the aggregate must run the evaluator');
  assert.ok(!/continue-on-error/.test(ci), 'no job or step may mask a failure with continue-on-error');
  assert.ok(!/secrets\./.test(ci), 'CI must not reference secrets');
  assert.ok(!/^\s+permissions:\n(?:\s+[^\n]*\n)*?\s+[a-z-]+: write/m.test(block), 'the aggregate must stay read-only');
  assert.ok(!/pull_request_target/.test(ci), 'CI must not use pull_request_target');
  // The new guard runs in the unconditional workflow-config job.
  const guard = jobBlock(ci, 'workflow-config');
  assert.match(guard, /node --test \.github\/scripts\/workflow-required-check\.test\.mjs/, 'CI must run the aggregate guard');
});

test('the aggregate conditions mirror the conditional jobs they classify', () => {
  const expectations = [
    ['go-static', /^    if: needs\.changes\.outputs\.go == 'true'$/m],
    ['go-test', /^    if: needs\.changes\.outputs\.go == 'true'$/m],
    ['sandbox-docker', /^    if: needs\.changes\.outputs\.go == 'true'$/m],
    ['frontend', /^    if: needs\.changes\.outputs\.frontend == 'true'$/m],
    ['frontend-unit', /^    if: needs\.changes\.outputs\.frontend == 'true'$/m],
    ['image', /^    if: github\.event_name != 'push' && needs\.changes\.outputs\.focus == '\[\]' && \(needs\.changes\.outputs\.go == 'true' \|\| needs\.changes\.outputs\.frontend == 'true'\)$/m],
    ['e2e', /^    if: needs\.changes\.outputs\.focus == '\[\]' && \(needs\.changes\.outputs\.go == 'true' \|\| needs\.changes\.outputs\.frontend == 'true'\)$/m],
  ];
  for (const [job, pattern] of expectations) {
    assert.match(jobBlock(ci, job), pattern, job + ' changed its condition without the aggregate classification following');
  }
  for (const job of ['changes', 'migration-expectations', 'workflow-config']) {
    const block = jobBlock(ci, job);
    assert.ok(!/^    if:/m.test(block), job + ' must stay unconditional so every pull request reports it');
  }
  // The pull request trigger must stay unfiltered so the aggregate exists on docs-only PRs.
  const on = ci.split(/^on:\n/m)[1].split(/^[a-z]/m)[0];
  const pullRequest = on.split(/^  pull_request:/m)[1]?.split(/^  [a-z_]+:/m)[0] ?? '';
  assert.ok(pullRequest.trim().split('\n').filter((line) => line.trim() && !line.trim().startsWith('#')).length === 0,
    'the pull_request trigger must not carry a path filter');
});

test('dependency-review.yml has no path filter and runs both jobs plus its aggregate', () => {
  assert.ok(!/^\s{2,6}paths:/m.test(dep), 'no path filter may gate the dependency review workflow or a job');
  assert.ok(!/paths-ignore:/.test(dep), 'no paths-ignore may gate the dependency review workflow');
  const review = jobBlock(dep, 'review');
  assert.match(review, /^    if: github\.event_name == 'pull_request'$/m, 'the review job stays pull-request scoped');
  const config = jobBlock(dep, 'config');
  assert.ok(!/^    if:/m.test(config), 'the configuration guard must run on every event');
  const required = jobBlock(dep, 'required');
  assert.match(required, /^    name: Dependency review required$/m, 'the aggregate must have a stable context name');
  assert.deepEqual(needsOf(required), ['config', 'review']);
  assert.match(required, /^    if: always\(\)$/m, 'the aggregate must run even when a job failed or was cancelled');
  assert.match(required, /node \.github\/scripts\/required-check\.mjs dependency/, 'the aggregate must run the evaluator');
  assert.ok(!/continue-on-error/.test(dep), 'no job or step may mask a failure with continue-on-error');
  assert.ok(!/secrets\.|pull_request_target/.test(dep), 'the dependency workflow must stay read-only and fork-safe');
});

test('both aggregates evaluate trusted code only: base commit on pull requests, current commit otherwise', () => {
  const checkoutWith = /      - uses: actions\/checkout@[0-9a-f]{40} # v\d+\.\d+\.\d+\n        with:\n((?:          [^\n]*\n)+)/;
  for (const [file, yaml] of [['ci.yml', ci], ['dependency-review.yml', dep]]) {
    const block = jobBlock(yaml, 'required');
    const checkout = checkoutWith.exec(block);
    assert.ok(checkout, file + ': the aggregate must pin the checkout of the evaluator explicitly');
    assert.match(checkout[1], /^          ref: \$\{\{ github\.event\.pull_request\.base\.sha \|\| github\.sha \}\}$/m,
      file + ': pull requests must evaluate the base commit, other events the current commit');
    assert.match(checkout[1], /^          persist-credentials: false$/m, file + ': the aggregate checkout must not persist credentials');
    // Nothing in the aggregate may read pull request head code or the merge commit.
    const code = block.split('\n').filter((line) => !line.trim().startsWith('#')).join('\n')
      .replace('ref: ${{ github.event.pull_request.base.sha || github.sha }}', 'ref: <trusted>');
    assert.ok(!/head\.sha|head\.ref|pull_request\.head|\bgithub\.sha\b/.test(code),
      file + ': the aggregate must only ever check out the trusted ref');
    assert.match(block, /if \[ ! -f "\$script" \]; then/, file + ': the aggregate must fail closed when the trusted ref has no evaluator');
    const bootstrap = block.split('if [ ! -f "$script" ]; then')[1].split(/\n {10}fi\n/)[0] ?? '';
    assert.ok(bootstrap.length > 0, file + ': the bootstrap branch must be present');
    // The bootstrap branch never runs a repository script from the checkout.
    assert.ok(!/node[^\n]*\.github\/scripts\//.test(bootstrap), file + ': the bootstrap branch must not run a repository script');
    assert.ok(!/node[^\n]*\$script/.test(bootstrap), file + ': the bootstrap branch must not run the evaluator');
    assert.ok(/!== 'success'|=== 'success'/.test(bootstrap), file + ': the bootstrap branch must require real job results');
    // Manual dispatch stays allowed on both workflows.
    assert.match(yaml, /^  workflow_dispatch:$/m, file + ': workflow_dispatch must stay allowed');
  }
  // ci.yml: the bootstrap requires every needed job to be success (strictly stronger).
  const ciBootstrap = jobBlock(ci, 'required').split('if [ ! -f "$script" ]; then')[1].split(/\n {10}fi\n/)[0];
  assert.match(ciBootstrap, /Object\.entries\(needs\)/, 'the CI bootstrap must inspect every needed job');
  assert.match(ciBootstrap, /\.filter\(\(\[, value\]\) => value\?\.result !== 'success'\)/, 'the CI bootstrap must require success for every job');
  // dependency-review.yml: both jobs must be success; only the review job may be skipped off pull requests.
  const depBootstrap = jobBlock(dep, 'required').split('if [ ! -f "$script" ]; then')[1].split(/\n {10}fi\n/)[0];
  assert.match(depBootstrap, /for \(const job of \['review', 'config'\]\)/, 'the dependency bootstrap must inspect both jobs');
  assert.match(depBootstrap, /job === 'review' && event !== 'pull_request' && result === 'skipped'/, 'only the review job may be skipped outside pull requests');
});

test('the CLI exits nonzero on a blocked aggregate and zero when every expected job passed', () => {
  const script = path.join(root, '.github', 'scripts', 'required-check.mjs');
  const run = (mode, event, needsJson) => {
    try {
      const out = execFileSync(process.execPath, [script, mode], {
        env: { ...process.env, EVENT: event, NEEDS_JSON: JSON.stringify(needsJson) },
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'pipe'],
      });
      return { code: 0, out };
    } catch (error) {
      return { code: error.status, out: String(error.stderr ?? '') };
    }
  };
  const skipped = Object.fromEntries(
    CI_JOBS.filter((job) => !['changes', 'migration-expectations', 'workflow-config'].includes(job))
      .map((job) => [job, 'skipped']),
  );
  const docsNeeds = needs({ ...ALL_SUCCESS, ...skipped }, docsOnly);
  assert.equal(run('ci', 'pull_request', docsNeeds).code, 0);
  const brokenNeeds = needs({ ...ALL_SUCCESS, ...skipped, 'go-test': 'failure' }, docsOnly);
  const broken = run('ci', 'pull_request', brokenNeeds);
  assert.notEqual(broken.code, 0);
  assert.match(broken.out, /go-test/);
  const depOk = run('dependency', 'pull_request', {
    review: { result: 'success' }, config: { result: 'success' },
  });
  assert.equal(depOk.code, 0);
  const depBad = run('dependency', 'pull_request', {
    review: { result: 'skipped' }, config: { result: 'success' },
  });
  assert.notEqual(depBad.code, 0);
});
