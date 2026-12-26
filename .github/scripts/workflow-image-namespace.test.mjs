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

test('a version tag publishes and releases only a commit CI verified on the default branch', () => {
  const yaml = workflow('container-images.yml');
  // The tag filter is a semantic version shape, never every v* tag.
  assert.match(yaml, /^  push:\n(?:    # [^\n]*\n)*    tags:\n      - "v\[0-9\]\*\.\[0-9\]\*\.\[0-9\]\*"\s*$/m);
  assert.ok(!/^\s+- "v\*"\s*$/m.test(yaml), 'the tag filter must not accept every v* tag');
  const build = jobBlock(yaml, 'build');
  assert.match(build, /github\.event_name == 'push' && github\.ref_type == 'tag'/, 'a tag push must be gated');
  assert.match(build, /compare\/\$DEFAULT\.\.\.\$SHA/, 'the tagged commit must be reachable from the default branch');
  assert.match(build, /select\(\.name == "CI" and \.conclusion == "success" and \.event == "push"/, 'the tag needs a green CI push run');
  assert.ok(build.includes('head_branch == "' + "'" + '"$DEFAULT"' + "'" + '"'), 'the green CI run must be on the default branch');
  // A tag still never reaches the deployment chain.
  const deploy = jobBlock(yaml, 'deploy');
  assert.match(deploy, /github\.event_name == 'workflow_run'/);
  assert.ok(!/ref_type|tags?/.test(deploy), 'the deploy job must not accept a tag trigger');
});

test('the release workflow writes notes for verified tags only and never deploys', () => {
  const yaml = workflow('release.yml');
  assert.ok(!/pull_request_target/.test(yaml), 'the release workflow must not use pull_request_target');
  assert.ok(!/^\s{2}pull_request:/m.test(yaml), 'a pull request must not reach the release workflow');
  assert.match(yaml, /^permissions:\n  contents: read$/m, 'workflow-level permissions must stay read-only');
  assert.ok(!/write-all/.test(yaml), 'the release workflow must not request write-all');
  assert.ok(!/packages:\s*write/.test(yaml), 'the release workflow never writes a package');
  assert.ok(!/cd\.yml|DEPLOY_WEBHOOK|deploy\//.test(yaml), 'the release workflow must not call the deployment chain');
  assert.ok(!/docker\/build-push-action|docker (build|push)|git push|push: true/.test(yaml), 'the release workflow builds and pushes no image');
  assert.ok(!/actions\/checkout|actions\/checkout/.test(yaml), 'the release workflow must not check out tag content');
  assert.ok(!/secrets\.(?!GITHUB_TOKEN)/.test(yaml), 'no secret other than the repository token');
  const notes = jobBlock(yaml, 'notes');
  assert.match(notes, /permissions:\n(?:      #[^\n]*\n)*      contents: write\n      actions: read/, 'only release notes may write, and only contents');
  assert.ok(!/contents:\s*write/.test(yaml.replace(notes, '')), 'no other job may write');
  assert.match(notes, /select\(\.name == "CI" and \.conclusion == "success" and \.event == "push"/, 'the release needs a green CI push run');
  assert.ok(notes.includes('head_branch == "' + "'" + '"$DEFAULT"' + "'" + '"'), 'the green CI run must be on the default branch');
  assert.match(notes, /compare\/\$DEFAULT\.\.\.\$sha/, 'the tagged commit must be reachable from the default branch');
  assert.match(notes, /gh release view "\$TAG"[\s\S]*gh release create "\$TAG"/, 'a retry must find the existing release before creating one');
  assert.match(notes, /--verify-tag/, 'the release must name the existing tag');
  assert.match(notes, /release-notes\.mjs/, 'the notes come from the validated CHANGELOG extraction script');
  assert.match(notes, /--notes-file/, 'the release must use the validated notes file');
  assert.ok(!/--generate-notes/.test(notes), 'the release must not fall back to generated notes');
});

test('.github/release.yml categorizes generated release notes', () => {
  const text = fs.readFileSync(path.join(root, '.github', 'release.yml'), 'utf8');
  assert.match(text, /^changelog:\s*$/m);
  assert.match(text, /^  categories:\s*$/m);
  assert.match(text, /labels:\s*\n\s+- "\*"/, 'a catch-all category keeps unlabeled changes in the notes');
  assert.match(text, /exclude:\n\s{4}authors:\n\s{6}- dependabot\[bot\]/);
});

test('the deployment guide states the real GHCR package visibility', () => {
  const readme = fs.readFileSync(path.join(root, 'deploy', 'README.md'), 'utf8');
  assert.ok(!readme.includes('公开仓库下该包默认匿名可拉取'), 'a personal-account package starts private and does not inherit visibility');
  assert.match(readme, /默认[^\n]*private|默认私有/, 'the guide must say the package starts private');
  assert.match(readme, /visibility|可见性/, 'the guide must explain changing package visibility');
  assert.match(readme, /ghcr\.io\/woyin\/rdtools-oss/);
});

test('docs/ci.md documents the release workflow and every Dependabot ecosystem', () => {
  const ci = fs.readFileSync(path.join(root, 'docs', 'ci.md'), 'utf8');
  assert.match(ci, /\| `Release` \|/, 'the workflow map must list the Release workflow');
  assert.match(ci, /GitHub Actions, npm, Go modules and Docker base images/, 'the Dependabot row must cover all four ecosystems');
  assert.match(ci, /release\.yml/, 'the page must name the release workflow');
});
