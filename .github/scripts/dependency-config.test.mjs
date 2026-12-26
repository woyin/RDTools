import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';

// Guards the Dependabot configuration and the public dependency-review
// workflow. No YAML dependency: both files are read as text, like the other
// workflow guards, so CI and a local checkout run the same checks with Node only.

const root = process.cwd();
const dependabotPath = path.join(root, '.github', 'dependabot.yml');
const workflowPath = path.join(root, '.github', 'workflows', 'dependency-review.yml');

// Every ecosystem and directory the repository's dependency manifests live in.
// A new manifest needs a line here, and every line must exist on disk.
const EXPECTED = [
  { ecosystem: 'github-actions', directory: '/', manifests: ['.github/workflows/ci.yml'] },
  { ecosystem: 'npm', directory: '/frontend', manifests: ['frontend/package.json', 'frontend/package-lock.json'] },
  { ecosystem: 'gomod', directory: '/backend-go', manifests: ['backend-go/go.mod', 'backend-go/go.sum'] },
  { ecosystem: 'docker', directory: '/', manifests: ['Dockerfile', 'compose.yaml'] },
];

function indentOf(line) {
  return line.length - line.trimStart().length;
}

function unquote(value) {
  const v = value.trim();
  if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) return v.slice(1, -1);
  return v;
}

function asList(value) {
  const v = value.trim();
  if (!v.startsWith('[') || !v.endsWith(']')) return null;
  try {
    return JSON.parse(v.replace(/'/g, '"'));
  } catch {
    return null;
  }
}

function field(lines, indent, key) {
  for (const line of lines) {
    if (indentOf(line) !== indent) continue;
    const m = new RegExp('^' + key + ':\\s*(.*)$').exec(line.trim());
    if (m) return m[1];
  }
  return null;
}

function parseGroups(lines) {
  const start = lines.findIndex((l) => indentOf(l) === 4 && l.trim() === 'groups:');
  if (start === -1) return {};
  const groups = {};
  let name = null;
  for (let i = start + 1; i < lines.length; i += 1) {
    const line = lines[i];
    const indent = indentOf(line);
    if (line.trim() === '' || line.trim().startsWith('#')) continue;
    if (indent <= 4) break;
    if (indent === 6) {
      const m = /^([A-Za-z0-9_-]+):\s*$/.exec(line.trim());
      name = m ? m[1] : null;
      if (name) groups[name] = { patterns: null, updateTypes: null };
      continue;
    }
    if (name && indent === 8) {
      const m = /^([A-Za-z0-9_-]+):\s*(.*)$/.exec(line.trim());
      if (!m) continue;
      if (m[1] === 'patterns') groups[name].patterns = asList(m[2]);
      if (m[1] === 'update-types') groups[name].updateTypes = asList(m[2]);
    }
  }
  return groups;
}

export function parseDependabot(text) {
  const lines = text.split(/\r?\n/);
  const raw = [];
  let current = null;
  for (const line of lines) {
    if (line.trim() === '' || line.trim().startsWith('#')) continue;
    const start = /^\s{2}-\s+package-ecosystem:\s*(\S+)\s*$/.exec(line);
    if (start) {
      current = { ecosystem: unquote(start[1]), lines: [] };
      raw.push(current);
      continue;
    }
    if (!current) continue;
    if (indentOf(line) <= 2) { current = null; continue; }
    current.lines.push(line);
  }
  return raw.map((entry) => ({
    ecosystem: entry.ecosystem,
    directory: unquote(field(entry.lines, 4, 'directory') ?? ''),
    interval: unquote(field(entry.lines, 6, 'interval') ?? ''),
    limit: unquote(field(entry.lines, 4, 'open-pull-requests-limit') ?? ''),
    prefix: unquote(field(entry.lines, 6, 'prefix') ?? ''),
    include: unquote(field(entry.lines, 6, 'include') ?? ''),
    groups: parseGroups(entry.lines),
    text: entry.lines.join('\n'),
  }));
}

export function assertDependabotConfig(text) {
  assert.match(text, /^version:\s*2\s*$/m, 'dependabot.yml must declare version 2');
  const entries = parseDependabot(text);
  const seen = entries.map((e) => e.ecosystem + ' ' + e.directory).sort();
  const expected = EXPECTED.map((e) => e.ecosystem + ' ' + e.directory).sort();
  assert.deepEqual(seen, expected, 'dependabot.yml must cover exactly the repository dependency ecosystems');
  for (const entry of entries) {
    const spec = EXPECTED.find((e) => e.ecosystem === entry.ecosystem && e.directory === entry.directory);
    const where = entry.ecosystem + ' in ' + entry.directory;
    const dir = path.join(root, spec.directory.replace(/^\//, ''));
    assert.ok(fs.existsSync(dir), where + ': the directory must exist');
    for (const manifest of spec.manifests) {
      assert.ok(fs.existsSync(path.join(root, manifest)), where + ': ' + manifest + ' must exist');
    }
    assert.equal(entry.interval, 'weekly', where + ' must run weekly');
    const limit = Number(entry.limit);
    assert.ok(Number.isInteger(limit) && limit >= 1 && limit <= 5, where + ' must cap open pull requests between 1 and 5');
    assert.ok(entry.prefix.length > 0, where + ' must set a commit message prefix');
    // No custom registry, credentials or updater code execution.
    assert.ok(
      !/registries:|insecure-external-code-execution|token:|username:/.test(entry.text),
      where + ' must not configure registries, credentials or code execution',
    );
    const groups = Object.values(entry.groups);
    assert.ok(groups.length >= 1, where + ' must group its updates');
    if (entry.ecosystem !== 'github-actions') {
      // Routine bumps are grouped; a major bump stays a separate pull request.
      assert.ok(
        groups.some((g) => Array.isArray(g.updateTypes) && g.updateTypes.length > 0 &&
          g.updateTypes.every((t) => t === 'minor' || t === 'patch')),
        where + ' must group minor and patch updates',
      );
    }
  }
  return entries;
}

export function jobBlock(yaml, job) {
  const lines = yaml.split(/\r?\n/);
  const start = lines.findIndex((l) => new RegExp('^  ' + job + ':\\s*$').test(l));
  assert.notEqual(start, -1, 'job ' + job + ' must exist');
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i += 1) {
    if (/^  [A-Za-z0-9_-]+:/.test(lines[i])) { end = i; break; }
  }
  return lines.slice(start, end).join('\n');
}

function triggerEvents(yaml) {
  const lines = yaml.split(/\r?\n/);
  const start = lines.findIndex((l) => /^on:\s*$/.test(l));
  assert.notEqual(start, -1, 'the workflow must declare on:');
  const events = [];
  for (let i = start + 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (line.trim() === '' || line.trim().startsWith('#')) continue;
    if (indentOf(line) === 0) break;
    if (indentOf(line) === 2) {
      const m = /^([A-Za-z0-9_]+):/.exec(line.trim());
      if (m) events.push(m[1]);
    }
  }
  return events;
}

export function assertDependencyWorkflow(yaml) {
  assert.ok(!/pull_request_target/.test(yaml), 'the workflow must not use pull_request_target');
  assert.deepEqual(
    triggerEvents(yaml).sort(),
    ['pull_request', 'push', 'workflow_dispatch'],
    'the workflow must react only to pull requests, default-branch pushes and manual runs',
  );
  assert.match(yaml, /^permissions:\n  contents: read$/m, 'workflow-level permissions must be contents: read');
  assert.ok(!/write-all|permissions:\s*write/.test(yaml), 'the workflow must not request write permissions');
  assert.ok(!/secrets\./.test(yaml), 'the workflow must not reference secrets');
  assert.ok(!/gh pr merge|auto-merge|git push|--auto\b/.test(yaml), 'the workflow must never merge, push or upgrade');
  assert.ok(!/workflow_run|issue_comment/.test(yaml), 'the workflow must not chain off another workflow run or a comment');
  assert.ok(!/npm (ci|install)|go (mod|get|build|test)|docker |curl /.test(yaml), 'the workflow must not install, build or fetch dependencies');
  assert.ok(!/^\s{2,6}paths:/m.test(yaml), 'no path filter may gate the workflow or a job: a skipped workflow leaves a required check missing');
  assert.ok(!/paths-ignore:/.test(yaml), 'no paths-ignore may gate the workflow or a job');
  assert.ok(!/contents:\s*write|packages:\s*write|id-token:\s*write/.test(yaml), 'no job may write to the repository, a package or an OIDC token');

  const review = jobBlock(yaml, 'review');
  assert.match(review, /if:\s*github\.event_name == 'pull_request'/, 'the review job must run only on pull requests');
  assert.match(review, /permissions:\n      contents: read\n      pull-requests: read/, 'the review job must stay read-only');
  assert.match(review, /uses: actions\/dependency-review-action@[0-9a-f]{40}\b/, 'the review job must pin the dependency review action to a full commit SHA');
  assert.match(review, /uses: actions\/dependency-review-action@[0-9a-f]{40} # v\d+\.\d+\.\d+\s*$/m, 'the pinned action must name its release version in a comment');
  assert.match(review, /fail-on-severity:\s*high/, 'the review must fail on high severity advisories');
  assert.match(review, /comment-summary-in-pr:\s*never/, 'no pull request comment, so no write permission is needed');
  assert.ok(!/uses: actions\/checkout/.test(review), 'the review job must not check out pull request code');

  const config = jobBlock(yaml, 'config');
  assert.match(config, /uses: actions\/checkout@[0-9a-f]{40} # v\d+\.\d+\.\d+\b/, 'the guard job must check out the repository pinned to a commit SHA');
  assert.match(config, /node --test \.github\/scripts\/dependency-config\.test\.mjs/, 'the guard job must run this test');
  assert.ok(!/^    if:/m.test(config), 'the configuration guard must run on every event, not behind a condition');

  const required = jobBlock(yaml, 'required');
  assert.match(required, /^    name: Dependency review required$/m, 'the aggregate must have a stable context name');
  assert.match(required, /^    needs:\s*\[review, config\]$/m, 'the aggregate must need the review and the configuration guard');
  assert.match(required, /^    if: always\(\)$/m, 'the aggregate must run even when a needed job failed or was cancelled');
  assert.match(required, /node \.github\/scripts\/required-check\.mjs dependency/, 'the aggregate must evaluate the dependency jobs');
  assert.ok(!/secrets\./.test(required), 'the aggregate must not reference secrets');
  const checkout = /      - uses: actions\/checkout@[0-9a-f]{40} # v\d+\.\d+\.\d+\n        with:\n((?:          [^\n]*\n)+)/.exec(required);
  assert.ok(checkout, 'the aggregate must pin the checkout of the evaluator explicitly');
  assert.match(checkout[1], /^          ref: \$\{\{ github\.event\.pull_request\.base\.sha \|\| github\.sha \}\}$/m,
    'the aggregate must evaluate the base commit on pull requests and the current commit otherwise');
  assert.match(checkout[1], /^          persist-credentials: false$/m, 'the aggregate checkout must not persist credentials');
  assert.ok(!/head\.sha|head\.ref|pull_request\.head/.test(required), 'the aggregate must never run pull request head code');
  assert.match(required, /if \[ ! -f "\$script" \]; then/, 'the aggregate must fail closed when the trusted ref has no evaluator');
  const bootstrap = required.split('if [ ! -f "$script" ]; then')[1].split(/\n {10}fi\n/)[0] ?? '';
  assert.ok(bootstrap.length > 0, 'the bootstrap branch must be present');
  assert.ok(!/node[^\n]*\$script|node[^\n]*\.github\/scripts\//.test(bootstrap), 'the bootstrap branch must not run a repository script');
  assert.match(bootstrap, /for \(const job of \['review', 'config'\]\)/, 'the bootstrap branch must require both dependency jobs');
  return { review, config, required };
}

test('dependabot.yml covers every dependency ecosystem with grouped, low-noise weekly updates', () => {
  const entries = assertDependabotConfig(fs.readFileSync(dependabotPath, 'utf8'));
  assert.equal(entries.length, 4, 'four ecosystems are configured');
});

test('the dependency review workflow stays read-only and public-pull-request scoped', () => {
  const yaml = fs.readFileSync(workflowPath, 'utf8');
  assertDependencyWorkflow(yaml);
});

test('the existing workflow guards still accept every workflow file', () => {
  const files = fs.readdirSync(path.join(root, '.github', 'workflows')).filter((f) => /\.ya?ml$/.test(f));
  assert.ok(files.includes('dependency-review.yml'), 'the new workflow must be present');
  for (const file of files) {
    const yaml = fs.readFileSync(path.join(root, '.github', 'workflows', file), 'utf8');
    assert.ok(!/pull_request_target/.test(yaml), file + ' must not use pull_request_target');
  }
});

test('the dependabot detector rejects missing coverage, noise and credentials', () => {
  const good = fs.readFileSync(dependabotPath, 'utf8');
  const npmEntry = /  # Frontend npm packages[\s\S]*?(?=\n  # Go modules)/;
  const variants = [
    ['missing npm ecosystem', good.replace(npmEntry, '')],
    ['daily schedule', good.replace('interval: weekly', 'interval: daily')],
    ['unlimited pull requests', good.replace('open-pull-requests-limit: 4', 'open-pull-requests-limit: 99')],
    ['ungrouped minor and patch', good.replace('update-types: ["minor", "patch"]', 'patterns: ["*"]')],
    ['custom registry', good.replace('    commit-message:\n      prefix: "deps"\n      include: scope', '    commit-message:\n      prefix: "deps"\n    registries:\n      - my-registry')],
    ['wrong version', good.replace('version: 2', 'version: 1')],
  ];
  for (const [label, yaml] of variants) {
    assert.throws(() => assertDependabotConfig(yaml), undefined, label);
  }
});

test('the workflow detector rejects writes, secrets, unpinned actions and merge steps', () => {
  const good = fs.readFileSync(workflowPath, 'utf8');
  const variants = [
    ['pull_request_target', good.replace('  pull_request:\n', '  pull_request_target:\n')],
    ['write permission', good.replace('permissions:\n  contents: read', 'permissions:\n  contents: write')],
    ['secrets reference', good.replace('        with:\n          fail-on-severity: high', '        with:\n          fail-on-severity: high\n        env:\n          TOKEN: ${{ secrets.DEPLOY_WEBHOOK_SECRET }}')],
    ['unpinned action', good.replace(/actions\/dependency-review-action@[0-9a-f]{40}/, 'actions/dependency-review-action@main')],
    ['floating version tag', good.replace(/actions\/dependency-review-action@[0-9a-f]{40}/, 'actions/dependency-review-action@v5')],
    ['short commit SHA', good.replace(/actions\/dependency-review-action@([0-9a-f]{7})[0-9a-f]{33}/, 'actions/dependency-review-action@$1')],
    ['missing version comment', good.replace(/# v\d+\.\d+\.\d+/, '')],
    ['pull request comment', good.replace('comment-summary-in-pr: never', 'comment-summary-in-pr: always')],
    ['checks out pull request code', good.replace('    steps:\n      # The action compares', '    steps:\n      - uses: actions/checkout@v7\n      # The action compares')],
    ['auto merge', good.replace('      - name: Verify the Dependabot configuration and the review boundary', '      - run: gh pr merge --auto 1\n      - name: Verify the Dependabot configuration and the review boundary')],
    ['missing guard step', good.replace('node --test .github/scripts/dependency-config.test.mjs', 'true')],
    ['workflow path filter', good.replace('  pull_request:\n', "  pull_request:\n    paths:\n      - 'frontend/package.json'\n")],
    ['job path filter', good.replace('  review:\n    name: Review dependency changes\n', "  review:\n    name: Review dependency changes\n    paths:\n      - 'frontend/package.json'\n")],
    ['paths-ignore filter', good.replace('  pull_request:\n', "  pull_request:\n    paths-ignore:\n      - '**.md'\n")],
    ['aggregate gated on success', good.replace('    if: always()', '    if: success()')],
    ['aggregate misses the configuration guard', good.replace('    needs: [review, config]', '    needs: [review]')],
    ['aggregate writes', good.replace('  required:\n    name: Dependency review required\n', '  required:\n    name: Dependency review required\n    permissions:\n      contents: write\n')],
    ['conditional configuration guard', good.replace('  config:\n    name: Dependency configuration guard\n', '  config:\n    name: Dependency configuration guard\n    if: github.event_name == \'push\'\n')],
  ];
  for (const [label, yaml] of variants) {
    assert.throws(() => assertDependencyWorkflow(yaml), undefined, label);
  }
});
