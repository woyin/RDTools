// Exercise the workflow's actual classification shell with an offline GitHub API.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const ci = readFileSync('.github/workflows/ci.yml', 'utf8')
const classify = ci.split('        id: areas\n')[1].split('        run: |\n')[1].split('\n\n')[0]
const tmp = mkdtempSync(join(tmpdir(), 'rd-impact-'))
const file = 'frontend/src/__tests__/features/my-work/grouping.test.ts'
const test = { filename: file, status: 'modified' }
const src = { filename: 'frontend/src/lib/apiError.ts', status: 'modified' }
let passed = 0
function check(rows, want, override = {}) {
  const env = { ...process.env, GITHUB_REPOSITORY: 'test/repo', PR: '1', RUNNER_TEMP: tmp,
    GITHUB_OUTPUT: join(tmp, 'outputs'), GITHUB_STEP_SUMMARY: '/dev/null', EVENT: 'pull_request',
    EXPECTED: String(rows.length), PAGES: JSON.stringify(rows.map(r => [r])), REVISION: 'a:b', ...override }
  execFileSync('bash', ['-eo', 'pipefail', '-c', `
    gh() { if [ "$2" = repos/test/repo/pulls/1 ]; then echo a:b; else echo "$PAGES"; fi; }
    : > "$GITHUB_OUTPUT"
    ${classify}`], { env })
  const result = Object.fromEntries(readFileSync(env.GITHUB_OUTPUT, 'utf8').trim().split('\n').map(s => s.split('=')))
  assert.deepEqual([result.go === 'true', result.frontend === 'true', JSON.parse(result.focus)], want)
  passed++
}
try {
  const full = [true, true, []], ui = [false, true, []], focused = [false, true, [file.slice(9)]]
  check([test], focused)
  check([{...test, status: 'added'}], focused)
  check([test, src], ui)
  check([{...test, status: 'removed'}], ui)
  check([{...test, previous_filename: src.filename, status: 'renamed'}], ui)
  check([{...test, previous_filename: 'backend-go/main.go', status: 'renamed'}], full)
  check([{filename: 'docs/ci.md'}], [false, false, []])
  check([{filename: 'backend-go/main.go'}], [true, false, []])
  check([{filename: 'backend-go/internal/api/openapi.json'}], full)
  check([test], full, {EXPECTED: '2'})
  check([test], full, {REVISION: 'a:c'})
  check([test], full, {EVENT: 'push'})
  check([test], full, {EVENT: 'workflow_dispatch'})
  check([{...test, filename: file + '\nREADME.md'}], full)
  check(Array(21).fill(test), ui)
  // Release-gating scripts under docs/ops/full-go are code, not prose; the
  // surrounding docs stay on the lightweight path.
  check([{filename: 'docs/ops/full-go/verify-compose.mjs'}], full)
  check([{filename: 'docs/ops/full-go/migration-expectations.test.mjs'}], full)
  check([{filename: 'docs/enterprise-security-ops.md'}], [false, false, []])
  // The push filter of the same workflow decides whether a push runs at all.
  // Evaluate its patterns in order the way GitHub does: the last match wins.
  const ignore = []
  for (const line of ci.split('    paths-ignore:\n')[1].split('\n')) {
    const entry = line.trim()
    if (!entry.startsWith('- ')) break
    ignore.push(entry.slice(2).replace(/^'(.*)'$/, '$1'))
  }
  assert.ok(ignore.length > 0, 'ci.yml declares no push paths-ignore')
  const glob = (pattern) => new RegExp('^' + pattern
    .replace(/[.+^$()|[\]\\{}]/g, '\\$&')
    .replace(/\*\*/g, '\u0000')
    .replace(/\*/g, '[^/]*')
    .replace(/\u0000/g, '.*')
    .replace(/\?/g, '[^/]') + '$')
  const ignored = (path) => ignore.reduce((state, pattern) => {
    const negated = pattern.startsWith('!')
    return glob(negated ? pattern.slice(1) : pattern).test(path) ? !negated : state
  }, false)
  const push = [
    ['docs/ops/full-go/verify-compose.mjs', false],
    ['docs/ops/full-go/migration-expectations.mjs', false],
    ['docs/ops/full-go/migration-expectations.test.mjs', false],
    ['docs/ci.md', true],
    ['docs/plans/2026-09-28-jira-replacement/verify-all.sh', true],
    ['README.md', true],
    ['deploy/deploy.sh', true],
    ['scripts/anything.sh', true],
    ['backend-go/main.go', false],
  ]
  for (const [path, want] of push) assert.equal(ignored(path), want, 'push filter: ' + path)
  console.log(`${passed} impact cases and ${push.length} push-filter cases passed`)
} finally { rmSync(tmp, {recursive: true, force: true}) }
