import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';

// Minimal indentation-aware reader for the workflow subset we need: it finds
// every step that calls docker/build-push-action and exposes the step's
// `with:` and `env:` mappings. No YAML dependency: CI runs this with Node only.
export function parseSteps(yaml) {
  const lines = yaml.split(/\r?\n/);
  const steps = [];
  let i = 0;
  while (i < lines.length) {
    const start = /^(\s*)-\s+(?:name|uses|id):/.exec(lines[i]);
    if (!start) { i += 1; continue; }
    const dashIndent = start[1].length;
    const keyIndent = dashIndent + 2;
    const block = [];
    let j = i;
    while (j < lines.length) {
      const line = lines[j];
      if (j > i) {
        if (line.trim() !== '' && !line.trimStart().startsWith('#')) {
          const indent = line.length - line.trimStart().length;
          if (indent <= dashIndent) break;
        }
      }
      block.push(line);
      j += 1;
    }
    steps.push(parseStepBlock(block, keyIndent));
    i = j;
  }
  return steps;
}

function unquote(value) {
  const v = value.trim();
  if ((v.startsWith("'") && v.endsWith("'")) || (v.startsWith('"') && v.endsWith('"'))) {
    return v.slice(1, -1);
  }
  return v;
}

function parseStepBlock(block, keyIndent) {
  const step = { uses: '', with: {}, env: {} };
  let section = null;
  for (const line of block) {
    const indent = line.length - line.trimStart().length;
    const trimmed = line.trim();
    if (trimmed === '' || trimmed.startsWith('#')) continue;
    if (indent === keyIndent) {
      section = null;
      const m = /^([A-Za-z0-9_-]+):(?:\s+(.*))?$/.exec(trimmed);
      if (!m) continue;
      const [, key, raw = ''] = m;
      if (key === 'uses') step.uses = unquote(raw);
      if (key === 'with' || key === 'env') section = key;
      continue;
    }
    if (section && indent > keyIndent) {
      const m = /^([A-Za-z0-9_-]+):(?:\s+(.*))?$/.exec(trimmed);
      if (!m) continue;
      // Nested mapping entries only; ignore keys deeper than one level.
      if (indent !== keyIndent + 2) continue;
      const [, key, raw = ''] = m;
      if (raw === '|' || raw === '>' || raw === '|-' || raw === '>-') continue;
      step[section][key] = unquote(raw);
    }
  }
  return step;
}

export function buildPushSteps(yaml) {
  return parseSteps(yaml).filter((step) => step.uses.startsWith('docker/build-push-action@'));
}

export function assertBuildPushStepSafe(step, where) {
  const env = step.env ?? {};
  const w = step.with ?? {};
  assert.equal(w.provenance, 'false', `${where}: provenance must be disabled (got ${JSON.stringify(w.provenance)})`);
  assert.equal(env.DOCKER_BUILD_SUMMARY, 'false', `${where}: DOCKER_BUILD_SUMMARY must be false`);
  assert.equal(env.DOCKER_BUILD_RECORD_UPLOAD, 'false', `${where}: DOCKER_BUILD_RECORD_UPLOAD must be false`);
  assert.equal(env.BUILDX_NO_DEFAULT_ATTESTATIONS, 'true', `${where}: BUILDX_NO_DEFAULT_ATTESTATIONS must be true`);
  assert.ok(!w.sbom || w.sbom === 'false', `${where}: sbom must not be enabled`);
  assert.ok(!w.attests || !/type=(provenance|sbom)/.test(w.attests), `${where}: attests must not add provenance or sbom`);
  // The fix must keep building: neither load nor push may be dropped.
  assert.ok(w.load === 'true' || w.push === 'true', `${where}: build output (load/push) must remain enabled`);
}

const workflowsDir = path.join(process.cwd(), '.github', 'workflows');

test('every docker/build-push-action step disables provenance, build record upload and summary', () => {
  const files = fs.readdirSync(workflowsDir).filter((f) => /\.ya?ml$/.test(f)).sort();
  const found = [];
  for (const file of files) {
    const yaml = fs.readFileSync(path.join(workflowsDir, file), 'utf8');
    for (const step of buildPushSteps(yaml)) {
      const where = `${file}:${step.uses}`;
      assertBuildPushStepSafe(step, where);
      found.push({ file, step });
    }
  }
  // A rename or deletion of the action must not silently make this test vacuous.
  assert.ok(found.length >= 3, `expected at least 3 docker/build-push-action steps, found ${found.length}`);
  assert.ok(found.some(({ file, step }) => file === 'container-images.yml' && step.with.push === 'true'), 'the publish step must still push');
  assert.ok(found.some(({ file }) => file === 'ci.yml'), 'CI must still build the delivery image');
});

test('the detector rejects unsafe provenance, summary, build record and sbom settings', () => {
  const good = `jobs:
  build:
    steps:
      - name: Build
        uses: docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc # v7.4.0
        env:
          DOCKER_BUILD_SUMMARY: 'false'
          DOCKER_BUILD_RECORD_UPLOAD: 'false'
          BUILDX_NO_DEFAULT_ATTESTATIONS: 'true'
        with:
          load: true
          provenance: false
`;
  const steps = buildPushSteps(good);
  assert.equal(steps.length, 1);
  assertBuildPushStepSafe(steps[0], 'good');

  const variants = [
    ['missing provenance', good.replace('          provenance: false\n', '')],
    ['detailed provenance', good.replace('provenance: false', 'provenance: mode=max')],
    ['summary enabled', good.replace("DOCKER_BUILD_SUMMARY: 'false'", "DOCKER_BUILD_SUMMARY: 'true'")],
    ['build record upload enabled', good.replace("DOCKER_BUILD_RECORD_UPLOAD: 'false'", "DOCKER_BUILD_RECORD_UPLOAD: 'true'")],
    ['default attestations allowed', good.replace("BUILDX_NO_DEFAULT_ATTESTATIONS: 'true'", "BUILDX_NO_DEFAULT_ATTESTATIONS: 'false'")],
    ['sbom enabled', good.replace('provenance: false', 'provenance: false\n          sbom: true')],
    ['attests provenance', good.replace('provenance: false', 'provenance: false\n          attests: type=provenance,mode=max')],
    ['no output', good.replace('load: true', 'load: false')],
  ];
  for (const [label, yaml] of variants) {
    const bad = buildPushSteps(yaml);
    assert.equal(bad.length, 1, label);
    assert.throws(() => assertBuildPushStepSafe(bad[0], label), undefined, label);
  }
});
