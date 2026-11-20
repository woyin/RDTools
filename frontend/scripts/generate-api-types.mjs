import { execFileSync } from 'node:child_process';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const schemaPath = resolve(frontendRoot, '../backend-go/internal/api/openapi.json');
const outputPath = resolve(frontendRoot, 'src/api/generated/schema.d.ts');

execFileSync(
  'npx',
  ['--no-install', 'openapi-typescript', schemaPath, '--output', outputPath],
  { cwd: frontendRoot, stdio: 'inherit' },
);
