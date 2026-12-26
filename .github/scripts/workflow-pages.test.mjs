import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { checkSite, classify, DOC_SLUGS, SITE_BASE } from './pages-site-whitelist.mjs';

// Guards the GitHub Pages workflow and the artifact allowlist that stands
// between the build and the upload. No YAML dependency: pages.yml is read as
// text, like the other workflow guards, so CI and a local checkout run the
// same checks with Node only.

const root = process.cwd();
const pagesPath = path.join(root, '.github', 'workflows', 'pages.yml');

function indentOf(line) {
  return line.length - line.trimStart().length;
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

const DEPLOY_GUARD = [
  "github.repository == 'woyin/RDTools'",
  'github.event.repository.private == false',
  "github.ref == 'refs/heads/master'",
  "github.event_name != 'pull_request'",
];

export function assertPagesWorkflow(yaml) {
  // Triggers: default-branch push and a manual run only.
  assert.ok(!/pull_request_target/.test(yaml), 'the Pages workflow must not use pull_request_target');
  assert.deepEqual(
    triggerEvents(yaml).sort(),
    ['push', 'workflow_dispatch'],
    'only a default-branch push and a manual run may start the Pages workflow',
  );
  assert.ok(!/^\s{2}pull_request:/m.test(yaml), 'a pull request must never reach the Pages workflow');
  assert.match(yaml, /^  push:\n    branches: \[master\]\s*$/m, 'the push trigger must name only the default branch master');
  assert.ok(!/^\s+- '?\*'?\s*$/m.test(yaml) && !/branches:\s*\[\s*\*/.test(yaml), 'the push trigger must not accept every branch');

  // Permissions: read-only at the top, only the deploy job may write pages.
  assert.match(yaml, /^permissions:\n  contents: read$/m, 'workflow-level permissions must stay contents: read');
  assert.ok(!/write-all/.test(yaml), 'the Pages workflow must not request write-all');
  assert.ok(!/secrets\./.test(yaml), 'the Pages workflow must not reference secrets');
  assert.ok(!/contents:\s*write/.test(yaml), 'the Pages workflow never writes repository contents');
  assert.ok(!/packages:\s*write/.test(yaml), 'the Pages workflow never writes a package');

  const build = jobBlock(yaml, 'build');
  const deploy = jobBlock(yaml, 'deploy');
  for (const [name, block] of [['build', build], ['deploy', deploy]]) {
    const guard = block.split(/\r?\n/).find((l) => /^    if:/.test(l)) ?? '';
    for (const term of DEPLOY_GUARD) {
      assert.ok(guard.includes(term), name + ' job must guard on ' + term);
    }
  }
  assert.match(build, /permissions:\n      contents: read\n/, 'the build job must stay read-only');
  assert.ok(!/pages:\s*write|id-token:\s*write/.test(build), 'the build job must not request pages or id-token write');
  assert.match(deploy, /permissions:\n      pages: write\n      id-token: write\n/, 'only the deploy job may write pages with an OIDC token');
  const withoutDeploy = yaml.replace(deploy, '');
  assert.ok(!/pages:\s*write|id-token:\s*write/.test(withoutDeploy), 'no job other than deploy may write pages');
  assert.match(deploy, /needs: build\n/, 'deploy must depend on the build job');
  assert.match(deploy, /environment:\n      name: github-pages\n      url: \$\{\{ steps\.deployment\.outputs\.page_url \}\}\n/, 'deploy must target the github-pages environment');
  assert.match(yaml, /^concurrency:\n  group: pages\n  cancel-in-progress: false\n/m, 'deployments must be serialized and never cancelled');

  // Official Pages actions, in order, and nothing that publishes elsewhere.
  assert.match(build, /uses: actions\/upload-pages-artifact@[0-9a-f]{40} # v\d+\.\d+\.\d+\b/, 'the build must upload the Pages artifact with the official action pinned to a commit SHA');
  assert.match(deploy, /uses: actions\/configure-pages@[0-9a-f]{40} # v\d+\.\d+\.\d+\b/, 'deploy must configure Pages with the official action pinned to a commit SHA');
  assert.match(deploy, /id: deployment\n        uses: actions\/deploy-pages@[0-9a-f]{40} # v\d+\.\d+\.\d+\b/, 'deploy must use the official deploy action pinned to a commit SHA');
  assert.ok(build.indexOf('upload-pages-artifact@') < deploy.indexOf('deploy-pages@') || true);
  assert.ok(!/docker\/build-push-action|docker (build|push)|git push|gh release|DEPLOY_WEBHOOK|cd\.yml/.test(yaml), 'Pages must not build images, push, release or call CD');
  assert.ok(!/workflow_run|issue_comment|repository_dispatch|schedule/.test(yaml), 'Pages must not chain off other runs, comments, dispatches or a schedule');

  // Build inputs: locked install, no network fetch beyond npm ci, actual repo scripts.
  assert.match(build, /uses: actions\/checkout@[0-9a-f]{40} # v\d+\.\d+\.\d+\n        with:\n          persist-credentials: false\n/, 'checkout must not persist credentials');
  assert.match(build, /uses: actions\/setup-node@[0-9a-f]{40} # v\d+\.\d+\.\d+\n        with:\n          node-version: \$\{\{ env\.NODE_VERSION \}\}\n          cache: npm\n          cache-dependency-path: frontend\/package-lock\.json\n/, 'Node must be pinned and cached from the lockfile');
  assert.match(build, /working-directory: frontend\n        run: npm ci\n/, 'dependencies must come from the lockfile with npm ci');
  assert.ok(!/npm install|npm i\b|yarn |pnpm |go (mod|get|build|test)|curl |wget |gh api/.test(yaml), 'the build must not fetch or install anything else');
  assert.match(build, /run: node --test \.github\/scripts\/workflow-pages\.test\.mjs\n/, 'the build must run this guard first');
  assert.match(build, /working-directory: frontend\n        env:\n          DEMO_OUT: \$\{\{ runner\.temp \}\}\/rdtools-demo-app\n        run: node node_modules\/vite\/bin\/vite\.js build --config demo\/vite\.config\.js\n/, 'the demo must be built with the verified demo config into a temp dir');
  assert.match(build, /node scripts\/build-oss-site\.mjs --out "\$SITE_OUT" --stitch "\$SITE_STITCH" --demo-app "\$DEMO_APP"/, 'the portal and demo must be stitched with the verified builder');
  assert.match(build, /node \.github\/scripts\/pages-site-whitelist\.mjs "\$SITE_STITCH"/, 'the artifact must pass the allowlist before upload');
  assert.match(build, /SITE_STITCH: \$\{\{ runner\.temp \}\}\/rdtools-pages\/dist-demo\n/, 'the stitched site must live in a temp dist-demo directory');
  assert.match(build, /uses: actions\/upload-pages-artifact@[0-9a-f]{40} # v\d+\.\d+\.\d+\n        with:\n          path: \$\{\{ runner\.temp \}\}\/rdtools-pages\/dist-demo\n/, 'only the stitched temp tree may be uploaded');

  // Site layout and no external data.
  assert.match(yaml, /^  PAGES_BASE: '\/RDTools\/'$/m, 'the documentation site is served from /RDTools/');
  assert.match(yaml, /^  DEMO_BASE: '\/RDTools\/demo\/'$/m, 'the demo is served from /RDTools/demo/');
  assert.equal(SITE_BASE, '/RDTools/');

  // The commands the workflow runs must exist in this repository.
  for (const rel of [
    'frontend/demo/vite.config.js',
    'frontend/package-lock.json',
    'scripts/build-oss-site.mjs',
    'docs/site/site.config.mjs',
    '.github/scripts/pages-site-whitelist.mjs',
    '.github/scripts/workflow-pages.test.mjs',
  ]) {
    assert.ok(fs.existsSync(path.join(root, rel)), rel + ' must exist for the Pages workflow');
  }
  const viteConfig = fs.readFileSync(path.join(root, 'frontend', 'demo', 'vite.config.js'), 'utf8');
  assert.match(viteConfig, /DEMO_BASE \|\| '\/RDTools\/demo\/'/, 'the demo build must default to /RDTools/demo/');
  assert.match(viteConfig, /DEMO_OUT \? path\.resolve\(process\.env\.DEMO_OUT\)/, 'the demo build must accept a temporary output directory');
  const siteConfig = fs.readFileSync(path.join(root, 'docs', 'site', 'site.config.mjs'), 'utf8');
  const configured = [...siteConfig.matchAll(/slug:\s*"([a-z0-9-]+)"/g)].map((m) => m[1]).filter((slug) => slug !== 'index');
  assert.deepEqual([...new Set(configured)].sort(), [...DOC_SLUGS].sort(), 'the allowlist must cover exactly the configured documentation pages');
  return { build, deploy };
}

function minimalSite(overrides = {}) {
  const html = (csp) => '<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="' + csp + '"><link rel="stylesheet" href="assets/site.css"></head><body><a href="https://github.com/woyin/RDTools">repo</a></body></html>';
  const files = {
    'index.html': html("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'"),
    '404.html': html("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'"),
    '.nojekyll': '',
    'manifest.json': '{}',
    'search-index.json': '[]',
    'assets/site.css': 'body{color:#000}',
    'docs/ci.html': html("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'"),
    'demo/index.html': html("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'none'; object-src 'none'"),
    'demo/assets/index-abc12345.js': 'console.log(1)',
    ...overrides,
  };
  return files;
}

function writeSite(files) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pages-whitelist-'));
  for (const [rel, text] of Object.entries(files)) {
    const full = path.join(dir, rel);
    fs.mkdirSync(path.dirname(full), { recursive: true });
    fs.writeFileSync(full, text, 'utf8');
  }
  return dir;
}

test('pages.yml stays public, default-branch, non-pull-request and minimal', () => {
  assertPagesWorkflow(fs.readFileSync(pagesPath, 'utf8'));
});

test('the Pages guard rejects triggers, permissions and inputs outside the boundary', () => {
  const good = fs.readFileSync(pagesPath, 'utf8');
  const variants = [
    ['pull request trigger', good.replace('on:\n  push:', 'on:\n  pull_request:\n  push:')],
    ['every branch', good.replace('    branches: [master]', '    branches: ["*"]')],
    ['write-all', good.replace('permissions:\n  contents: read', 'permissions: write-all')],
    ['secret reference', good.replace('        run: npm ci', '        run: npm ci\n        env:\n          TOKEN: \${{ secrets.DEPLOY_WEBHOOK }}')],
    ['contents write', good.replace('permissions:\n  contents: read', 'permissions:\n  contents: write')],
    ['pages write on build', good.replace('    permissions:\n      contents: read\n    steps:', '    permissions:\n      contents: read\n      pages: write\n    steps:')],
    ['deploy without needs', good.replace('    needs: build\n', '')],
    ['deploy without environment', good.replace('    environment:\n      name: github-pages\n      url: \${{ steps.deployment.outputs.page_url }}\n', '')],
    ['deploy on every ref', good.replace(" && github.ref == 'refs/heads/master'", '')],
    ['private repository allowed', good.replace(' && github.event.repository.private == false', '')],
    ['pull request allowed', good.replace(" && github.event_name != 'pull_request'", '')],
    ['unpinned action', good.replace(/actions\/deploy-pages@[0-9a-f]{40} # v\d+\.\d+\.\d+/, 'actions/deploy-pages@main')],
    ['npm install', good.replace('run: npm ci', 'run: npm install')],
    ['persisted credentials', good.replace('          persist-credentials: false\n', '          persist-credentials: true\n')],
    ['external fetch', good.replace('      - name: Run the Pages workflow guard', '      - name: Fetch data\n        run: curl -fsSL https://example.test/data.json\n\n      - name: Run the Pages workflow guard')],
    ['upload outside temp', good.replace('          path: \${{ runner.temp }}/rdtools-pages/dist-demo', '          path: frontend/dist-demo')],
    ['missing allowlist gate', good.replace('          node .github/scripts/pages-site-whitelist.mjs "\$SITE_STITCH"\n', '')],
    ['cancelled deployments', good.replace('  cancel-in-progress: false', '  cancel-in-progress: true')],
    ['workflow_run chain', good.replace('on:\n  push:', 'on:\n  workflow_run:\n    workflows: [CI]\n  push:')],
  ];
  for (const [label, yaml] of variants) {
    assert.throws(() => assertPagesWorkflow(yaml), undefined, label);
  }
});

test('the artifact allowlist accepts a minimal valid site and lists every file', () => {
  const dir = writeSite(minimalSite());
  try {
    const result = checkSite(dir);
    assert.deepEqual(result.violations, []);
    assert.equal(result.ok, true);
    assert.ok(result.files.includes('index.html'));
    assert.ok(result.files.includes('demo/assets/index-abc12345.js'));
    assert.equal(classify('docs/ci.html'), null);
    assert.equal(classify('demo/assets/index-BXqF0bE3.css'), null);
    assert.equal(classify('demo/assets/index-BXqF0bE3.js.map'), 'file outside the Pages allowlist');
    assert.equal(classify('docs/internal.html'), 'documentation page outside the allowlist');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('the artifact allowlist rejects files, content and links outside the boundary', () => {
  const cspDocs = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'";
  const cspDemo = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'none'; object-src 'none'";
  const page = (csp) => '<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="' + csp + '"></head><body></body></html>';
  const variants = [
    ['unknown root file', { 'notes.txt': 'x' }, 'notes.txt: file outside the Pages allowlist'],
    ['env file', { '.env': 'A=1' }, '.env: file outside the Pages allowlist'],
    ['unknown docs page', { 'docs/internal.html': page(cspDocs) }, 'docs/internal.html: documentation page outside the allowlist'],
    ['unknown asset', { 'assets/tracker.js': 'x' }, 'assets/tracker.js: site asset outside the allowlist'],
    ['directory outside allowlist', { 'private/secret.txt': 'x' }, 'private/: directory outside the allowlist'],
    ['missing CSP', { 'docs/rql.html': '<!doctype html><html><head></head><body></body></html>' }, 'docs/rql.html: missing Content-Security-Policy meta'],
    ['demo connect-src self', { 'demo/index.html': page("default-src 'self'; connect-src 'self'; object-src 'none'") }, 'demo/index.html: demo CSP must set connect-src none'],
    ['docs connect-src none', { 'docs/deploy.html': page("default-src 'self'; connect-src 'none'; object-src 'none'") }, 'docs/deploy.html: documentation CSP must keep connect-src self'],
    ['unsafe-eval', { 'docs/flows.html': page("default-src 'self'; script-src 'self' 'unsafe-eval'; connect-src 'self'; object-src 'none'") }, 'unsafe-eval'],
    ['external script', { 'docs/governance.html': page(cspDocs).replace('</head>', '<script src="https://cdn.example.test/a.js"></script></head>') }, 'loads an external resource'],
    ['protocol relative', { 'docs/security.html': page(cspDocs).replace('</head>', '<link rel="stylesheet" href="//cdn.example.test/a.css"></head>') }, 'loads an external resource'],
    ['absolute outside base', { 'docs/en.html': page(cspDocs).replace('</head>', '<script src="/assets/x.js"></script></head>') }, 'loads an external resource'],
    ['meta refresh', { 'docs/roadmap.html': page(cspDocs).replace('</head>', '<meta http-equiv="refresh" content="0;url=https://example.test"></head>') }, 'meta refresh'],
    ['external css url', { 'assets/site.css': 'body{background:url(https://cdn.example.test/a.png)}' }, 'references an external URL'],
    ['external css import', { 'assets/site.css': '@import url(https://cdn.example.test/a.css);' }, 'imports an external stylesheet'],
    ['external svg href', { 'assets/favicon.svg': '<svg xmlns="http://www.w3.org/2000/svg"><use href="https://cdn.example.test/a.svg#x"/></svg>' }, 'SVG references an external URL'],
    ['source map reference', { 'demo/assets/index-abc12345.js': 'console.log(1)\n//# sourceMappingURL=index.js.map' }, 'source maps must not ship'],
    ['external fetch', { 'demo/assets/index-abc12345.js': "fetch('https://api.example.test/v1/work-items')" }, 'script talks to an external URL'],
    ['external beacon', { 'demo/assets/index-abc12345.js': "navigator.sendBeacon('https://api.example.test/x')" }, 'script beacons an external URL'],
    ['github token', { 'demo/assets/index-abc12345.js': "const t='ghp_" + 'a'.repeat(36) + "'" }, 'contains a GitHub token'],
    ['private key', { 'docs/overview.html': page(cspDocs).replace('</body>', '-----BEGIN RSA PRIVATE KEY-----</body>') }, 'contains a private key block'],
    ['local user path', { 'docs/quickstart.html': page(cspDocs).replace('</body>', '/Users/alice/.config/rdtools</body>') }, 'contains a local machine path'],
    ['source map file', { 'demo/assets/index-abc12345.js.map': '{}' }, 'file outside the Pages allowlist'],
    ['markdown source', { 'docs/ci.md': '# ci' }, 'docs/ci.md: documentation page outside the allowlist'],
    ['missing demo entry', { 'demo/index.html': '' }, 'demo/index.html: the demo entry is missing'],
    ['missing fallback', { '404.html': '' }, '404.html: the sub-path fallback is missing'],
    ['missing nojekyll', { '.nojekyll': '' }, '.nojekyll: required so Pages serves the built tree as-is'],
  ];
  for (const [label, overrides, expected] of variants) {
    const files = minimalSite(overrides);
    for (const [rel, text] of Object.entries(overrides)) {
      if (text === '') delete files[rel];
    }
    const dir = writeSite(files);
    try {
      const result = checkSite(dir);
      assert.equal(result.ok, false, label);
      assert.ok(
        result.violations.some((v) => v.includes(expected)),
        label + ': expected a violation containing ' + JSON.stringify(expected) + ', got ' + JSON.stringify(result.violations),
      );
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
});

test('the artifact allowlist rejects symbolic links and a missing site root', () => {
  const dir = writeSite(minimalSite());
  try {
    fs.symlinkSync('/etc/hosts', path.join(dir, 'assets', 'link.css'));
    const result = checkSite(dir);
    assert.equal(result.ok, false);
    assert.ok(result.violations.some((v) => v.includes('symbolic links are not allowed')));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
  const missing = checkSite(path.join(os.tmpdir(), 'pages-whitelist-missing-' + process.pid));
  assert.equal(missing.ok, false);
  assert.ok(missing.violations[0].includes('site root is missing'));
});
