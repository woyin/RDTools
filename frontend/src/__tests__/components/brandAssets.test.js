import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../..');
const brandDir = path.join(repoRoot, 'docs/assets/brand');

describe('brand assets and shell metadata', () => {
  it('ships the required original SVG assets', () => {
    for (const name of [
      'rdtools-mark.svg',
      'rdtools-mark-mono.svg',
      'rdtools-logo-horizontal.svg',
      'rdtools-logo-horizontal-dark.svg',
      'rdtools-architecture.svg',
    ]) {
      const file = path.join(brandDir, name);
      expect(fs.existsSync(file), name).toBe(true);
      expect(fs.readFileSync(file, 'utf8')).toContain('<svg');
    }
  });

  it('keeps favicon identical to the brand mark and uses a subpath-safe icon link', () => {
    const mark = fs.readFileSync(path.join(brandDir, 'rdtools-mark.svg'), 'utf8');
    const favicon = fs.readFileSync(path.join(repoRoot, 'frontend/public/favicon.svg'), 'utf8');
    expect(favicon).toBe(mark);

    const html = fs.readFileSync(path.join(repoRoot, 'frontend/index.html'), 'utf8');
    expect(html).toContain('<title>RDTools');
    expect(html).toContain('href="./favicon.svg"');
    expect(html).not.toContain('href="/favicon.svg"');
    expect(html).not.toContain('<title>frontend</title>');
  });

  it('wires the mark into the login and sidebar shells without dropping the RDTools wordmark', () => {
    const login = fs.readFileSync(path.join(repoRoot, 'frontend/src/pages/Login.tsx'), 'utf8');
    const layout = fs.readFileSync(path.join(repoRoot, 'frontend/src/layouts/MainLayout.jsx'), 'utf8');
    expect(login).toContain("import BrandMark from '../components/BrandMark'");
    expect(login).toMatch(/<BrandMark[^>]*\/>[\s\S]*<h1[^>]*>RDTools<\/h1>/);
    expect(layout).toContain("import BrandMark from '../components/BrandMark'");
    expect(layout).toMatch(/<BrandMark[^>]*\/>[\s\S]*<h1[^>]*>RDTools<\/h1>/);
  });
});
