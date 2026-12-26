import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';

// Every external action (and external reusable workflow) reference must be
// pinned to a full 40-hex commit SHA with a release version comment, so the
// code CI executes is immutable while the version stays readable. Dependabot
// updates the SHA and the comment together, so the guard accepts any valid
// SHA/version pair instead of hard-coding one. Local references (./...) stay
// allowed. Kept as a standalone guard so the pinning policy can later be
// migrated to repository settings or a different allowlist without touching
// the other workflow guards.

const root = process.cwd();

const PIN = /^([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)?)@([0-9a-f]{40}) # (v\d+\.\d+\.\d+)$/;

export function usesRefs(yaml) {
  const refs = [];
  for (const line of yaml.split(/\r?\n/)) {
    if (line.trim().startsWith('#')) continue;
    const m = /^\s*(?:-\s+)?uses:\s*(.*?)\s*$/.exec(line);
    if (!m) continue;
    let value = m[1];
    if ((value.startsWith("'") && value.endsWith("'")) || (value.startsWith('"') && value.endsWith('"'))) {
      value = value.slice(1, -1);
    }
    refs.push(value);
  }
  return refs;
}

export function assertUsesPinned(yaml, where) {
  for (const ref of usesRefs(yaml)) {
    if (ref.startsWith('./')) continue;
    assert.ok(PIN.test(ref), where + ': ' + ref + ' must be pinned as owner/repo@<40-hex SHA> # vX.Y.Z');
  }
}

export function assertAllActionsPinned(files) {
  let count = 0;
  for (const { file, yaml } of files) {
    for (const ref of usesRefs(yaml)) {
      if (ref.startsWith('./')) continue;
      assert.ok(PIN.test(ref), file + ': ' + ref + ' must be pinned as owner/repo@<40-hex SHA> # vX.Y.Z');
      count += 1;
    }
  }
  return count;
}

function repoFiles() {
  const files = [];
  const workflowsDir = path.join(root, '.github', 'workflows');
  for (const name of fs.readdirSync(workflowsDir).filter((f) => /\.ya?ml$/.test(f)).sort()) {
    files.push({ file: '.github/workflows/' + name, yaml: fs.readFileSync(path.join(workflowsDir, name), 'utf8') });
  }
  const actionsDir = path.join(root, '.github', 'actions');
  if (fs.existsSync(actionsDir)) {
    for (const name of fs.readdirSync(actionsDir).sort()) {
      const action = path.join(actionsDir, name, 'action.yml');
      if (fs.existsSync(action)) files.push({ file: '.github/actions/' + name + '/action.yml', yaml: fs.readFileSync(action, 'utf8') });
    }
  }
  return files;
}

test('every external action is pinned to a full commit SHA with a version comment', () => {
  const files = repoFiles();
  const count = assertAllActionsPinned(files);
  assert.ok(count >= 40, 'expected at least 40 pinned external action references, found ' + count);
});

test('the pin guard rejects floating tags, branches, short SHAs and missing version comments', () => {
  const sha = '3d3c42e5aac5ba805825da76410c181273ba90b1';
  const good = 'jobs:\n  build:\n    steps:\n      - uses: actions/checkout@' + sha + ' # v7.0.1\n      - uses: ./.github/actions/go-cache\n';
  assert.equal(assertAllActionsPinned([{ file: 'good.yml', yaml: good }]), 1);
  assert.doesNotThrow(() => assertUsesPinned(good, 'good'));
  const variants = [
    ['floating major tag', good.replace('@' + sha + ' # v7.0.1', '@v7')],
    ['branch ref', good.replace('@' + sha + ' # v7.0.1', '@main')],
    ['short SHA', good.replace(sha, sha.slice(0, 7))],
    ['missing version comment', good.replace(' # v7.0.1', '')],
    ['non-semver comment', good.replace(' # v7.0.1', ' # latest')],
    ['branch-like ref', good.replace('@' + sha + ' # v7.0.1', '@release/v7')],
    ['docker image ref', good.replace('actions/checkout@' + sha + ' # v7.0.1', 'docker://alpine:3')],
  ];
  for (const [label, yaml] of variants) {
    assert.throws(() => assertAllActionsPinned([{ file: label, yaml }]), undefined, label);
  }
});
