// Run from the repo root with dependencies installed. Never change the checkout.
import { cpSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { resolve, join } from 'node:path'
import { execFileSync } from 'node:child_process'

const root = mkdtempSync(join(tmpdir(), 'rdtools-bench-'))
const go = join(root, 'backend-go')
const ui = join(root, 'frontend')
function change(file, from, to) {
  const source = readFileSync(file, 'utf8')
  if (!source.includes(from)) throw Error(`Update benchmark fixture ${file}`)
  writeFileSync(file, source.replace(from, to))
}
function measure(cwd, cmd, ...args) {
  const start = performance.now()
  execFileSync(cmd, args, { cwd, env: { ...process.env, GOCACHE: join(root, 'go-cache') }, stdio: ['ignore', 'ignore', 'inherit'] })
  return Math.round(performance.now() - start)
}
try {
  cpSync('backend-go', go, { recursive: true })
  cpSync('frontend', ui, { recursive: true, filter: p => !/^frontend\/(node_modules|dist|e2e-(report|artifacts|state)|tsconfig.tsbuildinfo|\.eslintcache)$/.test(p) })
  symlinkSync(resolve('frontend/node_modules'), join(ui, 'node_modules'), 'dir')
  for (const phase of ['cold', 'warm', 'incremental']) {
    if (phase === 'incremental') {
      change(join(go, 'internal/rql/lexer.go'), '位置 %d', '位置 #%d')
      change(join(ui, 'src/lib/apiError.ts'), '请求失败，请重试', '请求失败，请稍后重试')
    }
    const build = measure(go, 'go', 'build', './...')
    const types = measure(ui, 'npm', 'run', 'typecheck', '--', '--incremental', '--tsBuildInfoFile', join(root, 'tsbuildinfo'))
    const lint = measure(ui, 'npm', 'run', 'lint', '--', '--cache', '--cache-strategy', 'content', '--cache-location', join(root, 'eslintcache'))
    console.log(JSON.stringify({phase, goMs: build, typecheckMs: types, lintMs: lint}))
  }
} finally {
  rmSync(root, {recursive: true, force: true})
}
