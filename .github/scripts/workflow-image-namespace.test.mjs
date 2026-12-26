import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';

// Guards the public repository's image namespace and the boundary that keeps
// untrusted pull requests away from package writes and the deployment chain.
// No YAML dependency: the workflows are read as text, like the provenance guard.

const root = process.cwd();
const workflowsDir = path.join(root, '.github', 'workflows');
const NEW_IMAGE = 'ghcr.io/woyin/rdtools-oss';
// Built from parts so this file does not match its own scan.
const OLD_PACKAGE = new RegExp(['ghcr\\.io', 'woyin', 'rdtools'].join('/') + '(?![\\w-])');

const TEXT_EXT = new Set(['.md', '.yml', '.yaml', '.sh', '.mjs', '.js', '.ts', '.tsx', '.json', '.toml', '.go', '.txt']);
const TEXT_NAMES = new Set(['.env.example', '.gitignore', 'Dockerfile', 'LICENSE', 'Makefile']);

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === '.git' || entry.name === 'node_modules' || entry.name === 'dist' || entry.name === 'playwright-report') continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (TEXT_NAMES.has(entry.name) || TEXT_EXT.has(path.extname(entry.name))) out.push(full);
  }
  return out;
}

function workflow(name) {
  return fs.readFileSync(path.join(workflowsDir, name), 'utf8');
}

function jobBlock(yaml, job) {
  const lines = yaml.split(/\r?\n/);
  const start = lines.findIndex((l) => new RegExp('^  ' + job + ':\\s*$').test(l));
  assert.notEqual(start, -1, 'job ' + job + ' must exist');
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i += 1) {
    if (/^  [A-Za-z0-9_-]+:/.test(lines[i])) { end = i; break; }
  }
  return lines.slice(start, end).join('\n');
}

test('no file references the private repository package', () => {
  const files = walk(root);
  assert.ok(files.length > 50, 'scan must not be vacuous');
  const offenders = [];
  for (const file of files) {
    if (file.endsWith('workflow-image-namespace.test.mjs')) continue;
    const text = fs.readFileSync(file, 'utf8');
    if (OLD_PACKAGE.test(text)) offenders.push(path.relative(root, file));
  }
  assert.deepEqual(offenders, [], 'files must not reference the old package: ' + offenders.join(', '));
});

test('every image reference uses the new public package', () => {
  const expected = {
    '.github/workflows/cd.yml': /IMAGE: ghcr\.io\/woyin\/rdtools-oss/,
    'compose.yaml': /ghcr\.io\/woyin\/rdtools-oss:\$\{RDTOOLS_IMAGE_TAG/,
    '.env.example': /# RDTOOLS_IMAGE=ghcr\.io\/woyin\/rdtools-oss:latest/,
    'deploy/deploy.sh': /ghcr\.io\/woyin\/rdtools-oss/,
    'README.md': /ghcr\.io\/woyin\/rdtools-oss/,
    'deploy/README.md': /ghcr\.io\/woyin\/rdtools-oss/,
  };
  for (const [rel, pattern] of Object.entries(expected)) {
    assert.match(fs.readFileSync(path.join(root, rel), 'utf8'), pattern, rel + ' must name the new package');
  }
});

test('the publish workflow targets rdtools-oss and never derives the name from github.repository', () => {
  const yaml = workflow('container-images.yml');
  assert.match(yaml, /IMAGE_NAME: rdtools-oss/);
  assert.ok(yaml.includes("images: " + "$" + "{{ env.REGISTRY }}/" + "$" + "{{ steps.namespace.outputs.owner }}/" + "$" + "{{ env.IMAGE_NAME }}"), "publish must target owner/rdtools-oss via env.IMAGE_NAME");
  assert.ok(!/images:.*github\.repository/.test(yaml), 'image name must not come from github.repository');
  assert.ok(!/ghcr\.io\/\$\{\{ *github\.repository/.test(yaml));
  const build = jobBlock(yaml, 'build');
  assert.match(build, /github\.event\.workflow_run\.conclusion == 'success'/);
  assert.match(build, /github\.event\.workflow_run\.event == 'push'/);
  assert.match(build, /github\.event\.workflow_run\.head_repository\.full_name == github\.repository/);
  assert.match(build, /github\.event\.workflow_run\.head_branch == github\.event\.repository\.default_branch/);
  const deploy = jobBlock(yaml, 'deploy');
  assert.match(deploy, /github\.event\.workflow_run\.event == 'push'/);
  assert.match(deploy, /head_repository\.full_name == github\.repository/);
  assert.match(deploy, /head_branch == github\.event\.repository\.default_branch/);
});

test('pull requests run read-only and cannot publish or deploy', () => {
  const ci = workflow('ci.yml');
  assert.match(ci, /^permissions:\n  contents: read/m);
  assert.ok(!/secrets\./.test(ci), 'CI must not reference secrets');
  assert.ok(!/push: true/.test(ci), 'CI must not push an image');
  for (const file of fs.readdirSync(workflowsDir).filter((f) => /\.ya?ml$/.test(f))) {
    const yaml = workflow(file);
    assert.ok(!/pull_request_target/.test(yaml), file + ' must not use pull_request_target');
  }
  const merge = workflow('merge-when-green.yml');
  assert.match(merge, /github\.event\.comment\.user\.login == github\.repository_owner/);
  assert.match(workflow('cd.yml'), /IMAGE: ghcr\.io\/woyin\/rdtools-oss/);
});
