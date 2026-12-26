#!/usr/bin/env node
// Guards the GitHub Pages artifact for the public repository.
//
// The Pages site is a static documentation portal (/RDTools/) plus a
// synthetic-data demo (/RDTools/demo/). This checker runs after the build and
// before the upload, so only an allowlisted set of files can ever be published,
// every page keeps its same-origin content security policy, no page loads
// external data, and no credential or local machine path ships.
//
// Zero dependencies: usable as a module (tests) and as a CLI (pages.yml).
//   node .github/scripts/pages-site-whitelist.mjs <site-root>

import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

export const SITE_BASE = '/RDTools/';
export const MAX_FILE_BYTES = 5 * 1024 * 1024;
export const MAX_TOTAL_BYTES = 50 * 1024 * 1024;

// The documentation pages the site builder generates (docs/site/site.config.mjs).
export const DOC_SLUGS = [
  'ci', 'coding-governance', 'demo', 'deploy', 'en', 'flows', 'governance',
  'overview', 'quickstart', 'roadmap', 'rql', 'security', 'transition',
];

const TOP_FILES = new Set(['index.html', '404.html', '.nojekyll', '.gitignore', 'manifest.json', 'search-index.json']);
const ASSET_FILES = new Set(['favicon.svg', 'rdtools-mark.svg', 'site.css', 'site.js', 'search.js']);
const DIRS = new Set(['assets', 'docs', 'demo', 'demo/assets']);

// Returns null when the relative path is on the allowlist, else a reason.
export function classify(relativePath) {
  const rel = relativePath.split(path.sep).join('/');
  if (TOP_FILES.has(rel)) return null;
  if (rel.startsWith('docs/')) {
    const m = /^docs\/([a-z0-9-]+)\.html$/.exec(rel);
    if (m && DOC_SLUGS.includes(m[1])) return null;
    return 'documentation page outside the allowlist';
  }
  if (rel.startsWith('assets/')) {
    return ASSET_FILES.has(rel.slice('assets/'.length)) ? null : 'site asset outside the allowlist';
  }
  if (rel === 'demo/index.html' || rel === 'demo/favicon.svg') return null;
  if (/^demo\/assets\/[A-Za-z0-9._-]+\.(js|css)$/.test(rel)) return null;
  return 'file outside the Pages allowlist';
}

const SECRET_PATTERNS = [
  ['private key block', /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----/],
  ['GitHub token', /\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b/],
  ['cloud access key', /\bAKIA[0-9A-Z]{16}\b/],
  ['Slack token', /\bxox[baprs]-[A-Za-z0-9-]{10,}\b/],
  ['local machine path', /\/(?:Users|home)\/(?!<you>|&lt;you&gt;)[A-Za-z0-9._-]/],
];

// Resource loads that leave the site. Anchors (<a href>) may point at the
// public GitHub repository; only loaded resources are restricted.
const RESOURCE_TAG = /<(?:script|img|iframe|link|source|audio|video|embed|object)\b[^>]*?\b(?:src|href)\s*=\s*["']([^"']+)["']/gi;

function isSiteLocal(url, { allowDataImage = false } = {}) {
  const value = url.trim();
  if (value === '' || value.startsWith('#')) return true;
  if (value.startsWith('data:')) return allowDataImage;
  if (value.startsWith('//')) return false;
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(value)) return false;
  return value.startsWith('/') ? value.startsWith(SITE_BASE) : true;
}

export function checkHtml(rel, text, violations) {
  const demo = rel.startsWith('demo/');
  if (!/http-equiv=["']Content-Security-Policy["']/i.test(text)) {
    violations.push(rel + ': missing Content-Security-Policy meta');
  } else {
    // Attribute values are quoted with one quote style and contain the other.
    const tag = /<meta\b[^>]*http-equiv=["']Content-Security-Policy["'][^>]*>/i.exec(text);
    const csp = tag && /content=(?:"([^"]*)"|'([^']*)')/i.exec(tag[0]);
    const value = csp ? (csp[1] ?? csp[2]) : '';
    if (!/default-src 'self'/.test(value)) violations.push(rel + ': CSP must default to self');
    if (!/object-src 'none'/.test(value)) violations.push(rel + ': CSP must disable object-src');
    if (/unsafe-eval/.test(value)) violations.push(rel + ': CSP must not allow unsafe-eval');
    const connect = /connect-src ([^;]+)/.exec(value);
    if (!connect) violations.push(rel + ': CSP must declare connect-src');
    else if (demo && connect[1].trim() !== "'none'") violations.push(rel + ': demo CSP must set connect-src none');
    else if (!demo && connect[1].trim() !== "'self'") violations.push(rel + ': documentation CSP must keep connect-src self');
  }
  if (/<meta[^>]+http-equiv=["']refresh["']/i.test(text)) violations.push(rel + ': meta refresh is not allowed');
  RESOURCE_TAG.lastIndex = 0;
  let match;
  while ((match = RESOURCE_TAG.exec(text)) !== null) {
    const tag = match[0].toLowerCase();
    if (!isSiteLocal(match[1], { allowDataImage: tag.startsWith('<img') })) {
      violations.push(rel + ': loads an external resource: ' + match[1]);
    }
  }
}

export function checkCss(rel, text, violations) {
  if (/@import\s+(?:url\()?\s*["']?(?:https?:)?\/\//i.test(text)) violations.push(rel + ': imports an external stylesheet');
  const urlPattern = /url\(\s*["']?([^"')]+)["']?\s*\)/gi;
  let match;
  while ((match = urlPattern.exec(text)) !== null) {
    if (!isSiteLocal(match[1])) violations.push(rel + ': references an external URL: ' + match[1]);
  }
}

export function checkSvg(rel, text, violations) {
  if (/(?:xlink:href|href)\s*=\s*["'](?:https?:)?\/\//i.test(text)) violations.push(rel + ': SVG references an external URL');
  if (/url\(\s*["']?(?:https?:)?\/\//i.test(text)) violations.push(rel + ': SVG references an external URL');
}

export function checkJs(rel, text, violations) {
  if (/\/\/# sourceMappingURL=/.test(text)) violations.push(rel + ': source maps must not ship');
  const calls = /(?:fetch|WebSocket|EventSource)\s*\(\s*[`"']((?:https?:)?\/\/[^`"']+)/gi;
  let match;
  while ((match = calls.exec(text)) !== null) violations.push(rel + ': script talks to an external URL: ' + match[1]);
  if (/navigator\.sendBeacon\s*\(\s*[`"'](?:https?:)?\/\//.test(text)) violations.push(rel + ': script beacons an external URL');
}

export function checkContent(rel, text, violations) {
  for (const [label, pattern] of SECRET_PATTERNS) {
    if (pattern.test(text)) violations.push(rel + ': contains a ' + label);
  }
  const ext = path.extname(rel).toLowerCase();
  if (ext === '.html') checkHtml(rel, text, violations);
  else if (ext === '.css') checkCss(rel, text, violations);
  else if (ext === '.svg') checkSvg(rel, text, violations);
  else if (ext === '.js') checkJs(rel, text, violations);
  // .nojekyll and .gitignore are allowlisted metadata files with no extension.
  if (rel !== '.nojekyll' && rel !== '.gitignore'
    && ext !== '.html' && ext !== '.svg' && ext !== '.js' && ext !== '.css' && ext !== '.json') {
    violations.push(rel + ': unexpected file type');
  }
}

// Walks a built site directory and returns { ok, files, bytes, violations }.
export function checkSite(siteRoot) {
  const violations = [];
  const files = [];
  let bytes = 0;

  if (!fs.existsSync(siteRoot) || !fs.statSync(siteRoot).isDirectory()) {
    return { ok: false, files, bytes, violations: [siteRoot + ': site root is missing'] };
  }

  const walk = (dir, prefix) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const rel = prefix ? prefix + '/' + entry.name : entry.name;
      const full = path.join(dir, entry.name);
      const stat = fs.lstatSync(full);
      if (stat.isSymbolicLink()) {
        violations.push(rel + ': symbolic links are not allowed');
        continue;
      }
      if (stat.isDirectory()) {
        if (!DIRS.has(rel)) {
          violations.push(rel + '/: directory outside the allowlist');
          continue;
        }
        walk(full, rel);
        continue;
      }
      if (!stat.isFile()) {
        violations.push(rel + ': not a regular file');
        continue;
      }
      files.push(rel);
      const reason = classify(rel);
      if (reason) {
        violations.push(rel + ': ' + reason);
        continue;
      }
      if (stat.size > MAX_FILE_BYTES) {
        violations.push(rel + ': ' + stat.size + ' bytes exceeds the per-file limit');
        continue;
      }
      bytes += stat.size;
      checkContent(rel, fs.readFileSync(full, 'utf8'), violations);
    }
  };
  walk(siteRoot, '');

  if (bytes > MAX_TOTAL_BYTES) violations.push('site: ' + bytes + ' bytes exceeds the total limit');
  if (!files.includes('index.html')) violations.push('index.html: the documentation entry is missing');
  if (!files.includes('demo/index.html')) violations.push('demo/index.html: the demo entry is missing');
  if (!files.includes('404.html')) violations.push('404.html: the sub-path fallback is missing');
  if (!files.includes('.nojekyll')) violations.push('.nojekyll: required so Pages serves the built tree as-is');
  if (!files.some((f) => f.startsWith('demo/assets/') && f.endsWith('.js'))) {
    violations.push('demo/assets: the demo bundle is missing');
  }
  return { ok: violations.length === 0, files: files.sort(), bytes, violations };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const target = process.argv[2];
  if (!target) {
    console.error('usage: node .github/scripts/pages-site-whitelist.mjs <site-root>');
    process.exit(2);
  }
  const result = checkSite(path.resolve(target));
  if (!result.ok) {
    for (const violation of result.violations) console.error('pages-whitelist: ' + violation);
    process.exit(1);
  }
  console.log('pages-whitelist: ' + result.files.length + ' files, ' + (result.bytes / 1024).toFixed(1) + ' KB, all allowlisted');
}
