import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

// Guards the CHANGELOG-backed release notes path: the extraction script is
// deterministic and fail-closed, the historical v0.1.0/v0.1.1 sections still
// extract, a temporary v0.2.0 sample works, and release.yml protects existing
// releases without ever modifying CHANGELOG or creating tags.

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const script = path.join(root, '.github', 'scripts', 'release-notes.mjs');
const changelogPath = path.join(root, 'CHANGELOG.md');
const workflowPath = path.join(root, '.github', 'workflows', 'release.yml');

function sha256File(file) {
  return createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'release-notes-'));
}

function runCli(args) {
  return spawnSync(process.execPath, [script, ...args], { encoding: 'utf8' });
}

function sampleChangelog(v020Body, extraSections = '') {
  return [
    '# Changelog / 变更记录',
    '',
    '## [Unreleased]',
    '',
    '（暂无新条目）',
    '',
    '## [v0.1.0] - 2026-12-26',
    '',
    '### Added',
    '',
    '- 历史版本条目。',
    '',
    '## [v0.2.0] - 2026-12-27',
    '',
    v020Body,
    '',
    extraSections,
  ].join('\n');
}

const V020_BODY = [
  '版本说明 / Release summary.',
  '',
  '### Added',
  '',
  '- 自动提取版本化 CHANGELOG 正文 / Extract versioned CHANGELOG notes automatically.',
  '',
  '### Fixed',
  '',
  '- 重复版本安全失败 / Fail safely on duplicate versions.',
].join('\n');

test('historical v0.1.0 and v0.1.1 sections extract deterministically and CHANGELOG is untouched', () => {
  const before = sha256File(changelogPath);
  for (const [tag, marker] of [['v0.1.0', '### Added'], ['v0.1.1', '### Security']]) {
    const out = path.join(tmpDir(), 'notes.md');
    const first = runCli(['--tag', tag, '--changelog', changelogPath, '--date', '2026-12-26', '--out', out]);
    assert.equal(first.status, 0, first.stderr);
    const text1 = fs.readFileSync(out, 'utf8');
    assert.ok(text1.includes(marker), tag + ' must extract its category body');
    assert.ok(!text1.includes('## [v0.1.'), 'the version heading must not leak into the body');
    const second = runCli(['--tag', tag, '--changelog', changelogPath, '--date', '2026-12-26']);
    assert.equal(second.status, 0, second.stderr);
    assert.equal(second.stdout, text1, tag + ' extraction must be deterministic');
  }
  assert.equal(sha256File(changelogPath), before, 'extraction must never modify CHANGELOG.md');
});

test('a temporary bilingual v0.2.0 sample extracts both languages and fails closed on bad input', () => {
  const dir = tmpDir();
  const good = path.join(dir, 'CHANGELOG.md');
  fs.writeFileSync(good, sampleChangelog(V020_BODY));
  const out = path.join(dir, 'notes.md');
  const ok = runCli(['--tag', 'v0.2.0', '--changelog', good, '--date', '2026-12-27', '--out', out]);
  assert.equal(ok.status, 0, ok.stderr);
  const notes = fs.readFileSync(out, 'utf8');
  assert.ok(notes.includes('自动提取版本化 CHANGELOG 正文'));
  assert.ok(notes.includes('Extract versioned CHANGELOG notes automatically'));
  assert.ok(notes.includes('### Added') && notes.includes('### Fixed'));
  assert.ok(!notes.includes('历史版本条目'), 'only the requested version section is emitted');

  const cases = [
    ['missing version', sampleChangelog(V020_BODY).replace('## [v0.2.0] - 2026-12-27', '## [v0.2.1] - 2026-12-27'), '2026-12-27', /no CHANGELOG section for v0\.2\.0/],
    ['duplicate version', sampleChangelog(V020_BODY, '## [v0.2.0] - 2026-12-27\n\n### Fixed\n\n- duplicate.\n'), '2026-12-27', /duplicate CHANGELOG sections for v0\.2\.0/],
    ['missing date', sampleChangelog(V020_BODY).replace('## [v0.2.0] - 2026-12-27', '## [v0.2.0]'), '2026-12-27', /has no date/],
    ['invalid date', sampleChangelog(V020_BODY).replace('## [v0.2.0] - 2026-12-27', '## [v0.2.0] - 2026-02-30'), '2026-12-27', /invalid date/],
    ['date mismatch', sampleChangelog(V020_BODY), '2026-12-28', /tag\/commit date 2026-12-28 != CHANGELOG date 2026-12-27/],
    ['placeholder', sampleChangelog('（暂无新条目）'), '2026-12-27', /is a placeholder/],
    ['no category', sampleChangelog('- 只有条目 / only an item.'), '2026-12-27', /has no "### Category" subsections/],
    ['no items', sampleChangelog('### Added\n\n仅说明文字 / text only.'), '2026-12-27', /has no list items/],
    ['non-semver tag', sampleChangelog(V020_BODY), '2026-12-27', /not a semantic version tag/],
  ];
  for (const [name, text, date, pattern] of cases) {
    const file = path.join(dir, name.replace(/[^a-z0-9]+/gi, '-') + '.md');
    fs.writeFileSync(file, text);
    const sentinel = path.join(dir, name.replace(/[^a-z0-9]+/gi, '-') + '-out.md');
    fs.writeFileSync(sentinel, 'KEEP');
    const tag = name === 'non-semver tag' ? '0.2.0' : 'v0.2.0';
    const res = runCli(['--tag', tag, '--changelog', file, '--date', date, '--out', sentinel]);
    assert.notEqual(res.status, 0, name + ' must fail');
    assert.match(res.stderr, pattern, name + ' stderr: ' + res.stderr);
    assert.equal(fs.readFileSync(sentinel, 'utf8'), 'KEEP', name + ' must not write the output file on failure');
  }
});

test('release.yml extracts validated CHANGELOG notes and protects existing releases without tags', () => {
  const yaml = fs.readFileSync(workflowPath, 'utf8');
  assert.match(yaml, /release-notes\.mjs/, 'the workflow must run the dedicated extraction script');
  assert.match(yaml, /contents\/\.github\/scripts\/release-notes\.mjs\?ref=\$DEFAULT/, 'the script must be read from the default branch, not tag content');
  assert.match(yaml, /CHANGELOG\.md\?ref=\$SHA/, 'notes must be read from the tagged commit');
  assert.match(yaml, /--notes-file "\$RUNNER_TEMP\/release-notes\.md"/, 'the release must use the validated notes file');
  assert.ok(!/--generate-notes/.test(yaml), 'the release must not fall back to generated notes');
  assert.match(yaml, /gh release view "\$TAG"[\s\S]*gh release create "\$TAG"/, 'an existing release must be found before creating one');
  assert.match(yaml, /--verify-tag/, 'the release must name the existing tag');
  assert.match(yaml, /if: steps\.existing\.outputs\.exists != 'true'/, 'existing releases must skip extraction and creation');
  assert.ok(!/gh release (edit|delete)/.test(yaml), 'existing release notes must never be overwritten or deleted');
  assert.ok(!/actions\/checkout/.test(yaml), 'the workflow must not check out tag content');
  assert.ok(!/git tag|gh api[^\n]*tags/.test(yaml), 'the workflow must never create or move a tag');
  assert.ok(!/CHANGELOG\.md[^\n]*(push|PUT|PATCH|POST)/.test(yaml), 'the workflow must never write CHANGELOG.md');
});
