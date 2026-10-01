import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repositoryRoot = resolve(frontendRoot, '..');
const temporaryDirectory = mkdtempSync(join(tmpdir(), 'rdtools-openapi-'));
const schemaPath = join(temporaryDirectory, 'openapi.json');
const outputPath = join(frontendRoot, 'src/api/generated/schema.d.ts');

try {
  execFileSync(
    'uv',
    ['run', '--directory', 'backend', 'python3', 'scripts/export_openapi.py', schemaPath],
    { cwd: repositoryRoot, stdio: 'inherit' },
  );
  execFileSync(
    'npx',
    ['--no-install', 'openapi-typescript', schemaPath, '--output', outputPath],
    { cwd: frontendRoot, stdio: 'inherit' },
  );
} finally {
  rmSync(temporaryDirectory, { force: true, recursive: true });
}
