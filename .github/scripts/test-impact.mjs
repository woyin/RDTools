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
  console.log(`${passed} impact cases passed`)
} finally { rmSync(tmp, {recursive: true, force: true}) }
