// Evaluates the single stable aggregate check of a workflow from the `needs`
// context (`toJSON(needs)`) and the event name. The decision is a pure function
// so the classification can be tested offline; the CLI entry point is what the
// workflow step runs. No YAML or GitHub dependency: Node only, like the other
// guards.
//
// Why an aggregate: GitHub reports a check only when its job runs. A required
// check on a path-filtered or conditional job leaves every pull request that
// does not touch those paths waiting forever ("Expected"). The aggregate runs
// on every event (`if: always()`) and fails unless every job that the change
// detection required ran and succeeded, so a docs-only, one-sided or fork pull
// request passes with the expected jobs skipped, while a failure, a
// cancellation or a skipped job that should have run blocks the merge.

import { pathToFileURL } from 'node:url';

const BAD_RESULTS = new Set([
  'failure',
  'cancelled',
  'timed_out',
  'action_required',
  'startup_failure',
  'stale',
]);

export const CI_JOBS = [
  'changes',
  'migration-expectations',
  'workflow-config',
  'go-static',
  'go-test',
  'sandbox-docker',
  'frontend',
  'frontend-unit',
  'image',
  'e2e',
];

export const DEPENDENCY_JOBS = ['review', 'config'];

// Mirrors the `if:` conditions of the conditional jobs in ci.yml. A required
// job must have finished `success`; an optional job may be `skipped` (or have
// run and passed) but never failed or been cancelled.
export function classifyCiExpectations({ event, outputs = {} }) {
  const problems = [];
  if (typeof event !== 'string' || event.length === 0) problems.push('the event name is missing');

  const go = outputs.go;
  const frontend = outputs.frontend;
  const focus = outputs.focus;
  if (go !== 'true' && go !== 'false') {
    problems.push('change detection returned an unknown Go flag: ' + JSON.stringify(go));
  }
  if (frontend !== 'true' && frontend !== 'false') {
    problems.push('change detection returned an unknown frontend flag: ' + JSON.stringify(frontend));
  }
  let focusList = null;
  try {
    focusList = JSON.parse(focus ?? '');
    if (!Array.isArray(focusList) || !focusList.every((entry) => typeof entry === 'string')) {
      throw new Error('not a string array');
    }
  } catch {
    problems.push('change detection returned an unknown focus selection: ' + JSON.stringify(focus));
  }
  if (problems.length > 0) return { required: [], optional: [], problems };

  const goArea = go === 'true';
  const frontendArea = frontend === 'true';
  const focusEmpty = focusList.length === 0;
  const required = new Set(['changes', 'migration-expectations', 'workflow-config']);
  if (goArea) {
    required.add('go-static');
    required.add('go-test');
    required.add('sandbox-docker');
  }
  if (frontendArea) {
    required.add('frontend');
    required.add('frontend-unit');
  }
  // Same condition as the image and e2e jobs in ci.yml.
  if (event !== 'push' && focusEmpty && (goArea || frontendArea)) required.add('image');
  if (focusEmpty && (goArea || frontendArea)) required.add('e2e');
  return {
    required: CI_JOBS.filter((job) => required.has(job)),
    optional: CI_JOBS.filter((job) => !required.has(job)),
    problems,
  };
}

// Checks observed `needs.<job>.result` values against the expectations.
export function evaluateRequired({ jobs, required, optional, problems = [] }) {
  const allProblems = [...problems];
  const requiredSet = new Set(required);
  for (const job of [...required, ...optional]) {
    const observed = jobs?.[job]?.result;
    if (observed === undefined || observed === null || observed === '') {
      allProblems.push(job + ': no result was reported for this job');
      continue;
    }
    if (BAD_RESULTS.has(observed)) {
      allProblems.push(job + ': finished ' + observed);
      continue;
    }
    if (requiredSet.has(job) && observed !== 'success') {
      allProblems.push(job + ': was required to run and pass but finished ' + observed);
      continue;
    }
    if (!requiredSet.has(job) && observed !== 'skipped' && observed !== 'success') {
      allProblems.push(job + ': finished ' + observed);
    }
  }
  return { ok: allProblems.length === 0, problems: allProblems };
}

export function evaluateCiRequired({ event, needs }) {
  const jobs = needs ?? {};
  const changes = jobs.changes;
  if (!changes || !changes.result) {
    return { ok: false, problems: ['changes: no result was reported for the change detection job'] };
  }
  if (changes.result !== 'success') {
    // Without a successful classification the expected jobs cannot be known:
    // fail closed and still report every other job that failed or was cancelled.
    const problems = [
      'changes: change detection finished ' + changes.result + '; the expected jobs cannot be known',
    ];
    for (const job of CI_JOBS.filter((name) => name !== 'changes')) {
      const observed = jobs[job]?.result;
      if (observed && BAD_RESULTS.has(observed)) problems.push(job + ': finished ' + observed);
    }
    return { ok: false, problems };
  }
  const classification = classifyCiExpectations({ event, outputs: changes.outputs ?? {} });
  return evaluateRequired({
    jobs,
    required: classification.required,
    optional: classification.optional,
    problems: classification.problems,
  });
}

export function evaluateDependencyRequired({ event, needs }) {
  const jobs = needs ?? {};
  const problems = [];
  if (typeof event !== 'string' || event.length === 0) problems.push('the event name is missing');
  const required = event === 'pull_request' ? ['review', 'config'] : ['config'];
  const optional = DEPENDENCY_JOBS.filter((job) => !required.includes(job));
  return evaluateRequired({ jobs, required, optional, problems });
}

function main() {
  const mode = process.argv[2];
  const event = process.env.EVENT ?? '';
  let needs;
  try {
    needs = JSON.parse(process.env.NEEDS_JSON ?? '');
  } catch {
    console.error('::error::NEEDS_JSON is missing or not valid JSON');
    process.exit(1);
  }
  let result;
  if (mode === 'ci') result = evaluateCiRequired({ event, needs });
  else if (mode === 'dependency') result = evaluateDependencyRequired({ event, needs });
  else {
    console.error('usage: required-check.mjs <ci|dependency>');
    process.exit(2);
  }
  console.log(JSON.stringify({
    mode,
    event,
    ok: result.ok,
    results: Object.fromEntries(
      Object.entries(needs ?? {}).map(([job, value]) => [job, value?.result ?? null]),
    ),
  }));
  if (!result.ok) {
    for (const problem of result.problems) console.error('::error::' + problem);
    process.exit(1);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main();
