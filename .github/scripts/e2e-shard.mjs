#!/usr/bin/env node
// Splits the browser specs into shards that take about the same time.
//
// Weights are seconds of test time per file, read from e2e-durations.json; a
// file missing from the table gets the median weight, so a new spec is always
// assigned to exactly one shard.
//
//   node .github/scripts/e2e-shard.mjs <current> <total>        files of that shard
//   node .github/scripts/e2e-shard.mjs <total> --check          balance of every shard
//   node .github/scripts/e2e-shard.mjs --update-durations <log>  refresh the weights from
//                                                                 `gh run view --job <id> --log`
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const frontend = join(here, '..', '..', 'frontend');
const table = join(here, 'e2e-durations.json');
const isSpec = (name) => /\.(spec|test)\.?[cm]?[jt]sx?$/.test(name);

function specFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    return entry.isDirectory() ? specFiles(path) : isSpec(entry.name) ? [relative(frontend, path)] : [];
  });
}

const [first, second, ...rest] = process.argv.slice(2);

if (first === '--update-durations') {
  // List reporter lines: "<timestamp>   ✓   1 e2e/file.spec.ts:5:1 › title (2.2s)".
  const seconds = {};
  for (const log of [second, ...rest]) {
    for (const line of readFileSync(log, 'utf8').split('\n')) {
      const match = line.match(/(\S+\.spec\.ts):\d+:\d+\s+›\s+.*\((\d+(?:\.\d+)?)(ms|s|m)\)\s*$/);
      if (!match) continue;
      const value = match[3] === 'ms' ? +match[2] / 1000 : match[3] === 'm' ? +match[2] * 60 : +match[2];
      seconds[match[1]] = (seconds[match[1]] || 0) + value;
    }
  }
  const files = Object.keys(seconds);
  if (!files.length) throw new Error('no list reporter lines found in ' + rest.join(', '));
  const weights = {};
  for (const file of files.sort((a, b) => seconds[b] - seconds[a])) weights[file] = Math.round(seconds[file] * 10) / 10;
  writeFileSync(table, JSON.stringify(weights, null, 2) + '\n');
  console.log(`recorded ${files.length} files, ${Math.round(Object.values(seconds).reduce((a, b) => a + b, 0))} seconds of test time`);
  process.exit(0);
}

const check = second === '--check';
const total = Number(check ? first : second);
const current = check ? 0 : Number(first);
if (!Number.isInteger(total) || total < 1 || (!check && (!Number.isInteger(current) || current < 1 || current > total))) {
  console.error('usage: e2e-shard.mjs <current> <total> | <total> --check | --update-durations <log...>');
  process.exit(2);
}

const weights = JSON.parse(readFileSync(table, 'utf8'));
const known = Object.values(weights).sort((a, b) => a - b);
const weightOf = (file) => weights[file] ?? known[Math.floor(known.length / 2)] ?? 5;
const files = specFiles(join(frontend, 'e2e'));
if (!files.length) throw new Error('no spec files under ' + join(frontend, 'e2e'));

// Longest processing time first: every file goes to the shard with the least work so far.
const shards = Array.from({ length: total }, () => ({ seconds: 0, files: [] }));
for (const file of [...files].sort((a, b) => weightOf(b) - weightOf(a) || a.localeCompare(b))) {
  const target = shards.reduce((least, shard) => (shard.seconds < least.seconds ? shard : least));
  target.files.push(file);
  target.seconds += weightOf(file);
}
for (const shard of shards) shard.files.sort();

if (check) {
  for (const [index, shard] of shards.entries()) {
    console.log(`shard ${index + 1}/${total}: ${shard.seconds.toFixed(1)}s, ${shard.files.length} files: ${shard.files.join(' ')}`);
  }
  const heaviest = Math.max(...shards.map((shard) => shard.seconds));
  const average = shards.reduce((sum, shard) => sum + shard.seconds, 0) / total;
  console.log(`heaviest shard is ${(heaviest / average).toFixed(2)}x the average`);
  process.exit(0);
}

if (!shards[current - 1].files.length) {
  console.error(`shard ${current}/${total} has no files`);
  process.exit(1);
}
console.log(shards[current - 1].files.join('\n'));
