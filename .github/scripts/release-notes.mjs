#!/usr/bin/env node
// Extract and validate the release notes for one semantic version tag from the
// versioned CHANGELOG. Pure Node, zero dependencies, read-only: it never edits
// CHANGELOG, never creates tags and never calls GitHub. Every check runs before
// any output file is written, so a release job fails closed on a missing,
// duplicate, placeholder or stale section instead of publishing bad notes.

import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

export const TAG_RE = /^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z.-]+)?$/;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const HEADING_RE = /^##\s+(.*)$/;
const BRACKET_LABEL_RE = /^\[([^\]]+)\](?:\s+-\s+(.*))?\s*$/;
const CATEGORY_RE = /^###\s+\S/;
const ITEM_RE = /^\s*[-*]\s+\S/;
const PLACEHOLDER_RE = /^[（(]?\s*(暂无新条目|暂无变更|待补充|待定|tbd|todo|n\/a|no changes?|none)\s*[）)]?[.。]?$/i;

export function isValidDate(value) {
  if (!DATE_RE.test(value)) return false;
  const [y, m, d] = value.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

export function normalizeVersion(label) {
  return label.startsWith('v') ? label.slice(1) : label;
}

export function sha256(text) {
  return createHash('sha256').update(text, 'utf8').digest('hex');
}

export function extractReleaseNotes(changelogText, tag, commitDate) {
  if (!TAG_RE.test(tag)) throw new Error('not a semantic version tag: ' + tag);
  if (!isValidDate(commitDate)) throw new Error('commit date is not a valid YYYY-MM-DD date: ' + commitDate);
  const lines = changelogText.replace(/\r\n?/g, '\n').split('\n');
  const sections = [];
  let current = null;
  for (let i = 0; i < lines.length; i += 1) {
    const heading = HEADING_RE.exec(lines[i]);
    if (!heading) continue;
    if (current) {
      current.end = i;
      sections.push(current);
    }
    const bracket = BRACKET_LABEL_RE.exec(heading[1].trim());
    current = {
      label: bracket ? bracket[1].trim() : null,
      dateRaw: bracket && bracket[2] ? bracket[2].trim() : '',
      start: i,
      end: lines.length,
    };
  }
  if (current) sections.push(current);

  const version = normalizeVersion(tag);
  const matches = sections.filter((s) => s.label !== null && normalizeVersion(s.label) === version);
  if (matches.length === 0) throw new Error('no CHANGELOG section for ' + tag);
  if (matches.length > 1) throw new Error('duplicate CHANGELOG sections for ' + tag + ' (' + matches.length + ')');

  const section = matches[0];
  if (!section.dateRaw) {
    throw new Error('section [' + section.label + '] has no date; expected "## [' + tag + '] - YYYY-MM-DD"');
  }
  if (!isValidDate(section.dateRaw)) {
    throw new Error('section [' + section.label + '] has an invalid date: ' + section.dateRaw);
  }
  if (section.dateRaw !== commitDate) {
    throw new Error('tag/commit date ' + commitDate + ' != CHANGELOG date ' + section.dateRaw + ' for ' + tag);
  }

  const bodyLines = lines.slice(section.start + 1, section.end);
  while (bodyLines.length && bodyLines[0].trim() === '') bodyLines.shift();
  while (bodyLines.length && bodyLines[bodyLines.length - 1].trim() === '') bodyLines.pop();
  const body = bodyLines.join('\n');
  const compact = body.replace(/\s+/g, ' ').trim();
  if (!compact) throw new Error('CHANGELOG section for ' + tag + ' is empty');
  if (PLACEHOLDER_RE.test(compact)) throw new Error('CHANGELOG section for ' + tag + ' is a placeholder');
  if (!bodyLines.some((line) => CATEGORY_RE.test(line))) {
    throw new Error('CHANGELOG section for ' + tag + ' has no "### Category" subsections');
  }
  if (!bodyLines.some((line) => ITEM_RE.test(line))) {
    throw new Error('CHANGELOG section for ' + tag + ' has no list items');
  }

  const notes = body + '\n';
  return { tag, version, date: section.dateRaw, body, notes, sha256: sha256(notes) };
}

export function parseArgs(argv) {
  const allowed = new Set(['tag', 'changelog', 'date', 'out']);
  const args = {};
  for (let i = 0; i < argv.length; i += 1) {
    const raw = argv[i];
    if (!raw.startsWith('--')) throw new Error('unexpected argument: ' + raw);
    const key = raw.slice(2);
    if (!allowed.has(key)) throw new Error('unknown option: ' + raw);
    if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) throw new Error('missing value for ' + raw);
    if (Object.prototype.hasOwnProperty ? Object.prototype.hasOwnProperty.call(args, key) : Object.hasOwn(args, key)) {
      throw new Error('duplicate option: ' + raw);
    }
    args[key] = argv[i + 1];
    i += 1;
  }
  for (const required of ['tag', 'changelog', 'date']) {
    if (!args[required]) throw new Error('missing required option --' + required);
  }
  return args;
}

export function run(argv = process.argv.slice(2)) {
  try {
    const args = parseArgs(argv);
    const changelog = fs.readFileSync(path.resolve(args.changelog), 'utf8');
    const result = extractReleaseNotes(changelog, args.tag, args.date);
    if (args.out) {
      const outPath = path.resolve(args.out);
      fs.mkdirSync(path.dirname(outPath), { recursive: true });
      fs.writeFileSync(outPath, result.notes, 'utf8');
      process.stdout.write('wrote ' + outPath + ' (' + Buffer.byteLength(result.notes) + ' bytes, sha256 ' + result.sha256 + ')\n');
    } else {
      process.stdout.write(result.notes);
    }
    return 0;
  } catch (error) {
    process.stderr.write('release-notes: ' + (error && error.message ? error.message : String(error)) + '\n');
    return 1;
  }
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) process.exitCode = run();
