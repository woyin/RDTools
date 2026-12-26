import assert from 'node:assert/strict';
import test from 'node:test';
import { assertMigrationStatus, expectedMigrations, loadGraph } from './migration-expectations.mjs';
import { assertVersionSurface, resolveVersionExpectations } from './verify-compose.mjs';

test('the committed migration graph yields its own count and head', () => {
  const graph = loadGraph();
  assert.ok(graph.count > 0);
  assert.deepEqual(graph.heads, ['20261226_0051']);
  assert.equal(graph.count, graph.ids.length);
});

test('a stale hard-coded count is rejected', () => {
  const graph = loadGraph();
  const stale = { supported: graph.ids.slice(0, 88), heads: graph.heads };
  assert.throws(() => assertMigrationStatus(stale, graph), /supported count 88 != graph \d+/);
});

test('a stale head is rejected', () => {
  const graph = loadGraph();
  assert.throws(() => assertMigrationStatus({ supported: graph.ids, heads: ['20261120_0041'] }, graph), /migration heads differ/);
});

test('a missing or extra revision is rejected even at the right count', () => {
  const graph = loadGraph();
  const swapped = [...graph.ids.slice(1), 'not-a-revision'];
  assert.throws(() => assertMigrationStatus({ supported: swapped, heads: graph.heads }, graph), /supported revisions differ/);
});

test('a duplicated revision is rejected', () => {
  const graph = loadGraph();
  const duplicated = [...graph.ids.slice(0, -1), graph.ids[0]];
  assert.throws(() => assertMigrationStatus({ supported: duplicated, heads: graph.heads }, graph), /lists a revision twice/);
});

test('a missing status is rejected', () => {
  const graph = loadGraph();
  assert.throws(() => assertMigrationStatus(undefined, graph), /migration status JSON is missing/);
  assert.throws(() => assertMigrationStatus({ heads: graph.heads }, graph), /migration supported must be an array/);
});

test('an anomalous graph is rejected', () => {
  assert.throws(() => expectedMigrations([]), /non-empty array/);
  assert.throws(() => expectedMigrations([{ id: 'a', parents: [] }, { id: 'a', parents: [] }]), /duplicate migration revision a/);
  assert.throws(() => expectedMigrations([{ id: 'a', parents: ['ghost'] }]), /unknown parent ghost/);
  assert.throws(() => expectedMigrations([{ id: 'a', parents: ['b'] }, { id: 'b', parents: ['a'] }]), /cycle/);
  assert.throws(() => expectedMigrations([{ id: 'a', parents: ['a'] }]), /its own parent/);
  assert.throws(() => expectedMigrations([{ id: 'a', parents: ['b', 'b'] }, { id: 'b', parents: [] }]), /lists a parent twice/);
});


const versionSurface = (overrides = {}) => ({
  health: { status: 'ok', uptime_seconds: 1.25, components: { database: { ok: true } }, timestamp: '2026-01-01T00:00:00Z', version: '0.0.0-dev', ...overrides.health },
  healthVersion: { commit: 'abc123', ...overrides.healthVersion },
  versionJson: { commit: 'abc123', version: '0.0.0-dev', ...overrides.versionJson },
  openapi: { openapi: '3.1.0', info: { version: '0.1.0' }, paths: { '/health': {} }, ...overrides.openapi },
});

test('version expectations fall back to RDTOOLS_BUILD_COMMIT and unknown', () => {
  assert.deepEqual(resolveVersionExpectations([], {}), { expectedVersion: '', expectedCommit: 'unknown' });
  assert.deepEqual(resolveVersionExpectations([], { RDTOOLS_BUILD_COMMIT: 'abc123' }), { expectedVersion: '', expectedCommit: 'abc123' });
});

test('environment and flags override the version expectations', () => {
  assert.deepEqual(
    resolveVersionExpectations([], { RDTOOLS_BUILD_COMMIT: 'abc123', RDTOOLS_VERIFY_EXPECTED_COMMIT: 'def456', RDTOOLS_VERIFY_EXPECTED_VERSION: '0.2.0' }),
    { expectedVersion: '0.2.0', expectedCommit: 'def456' });
  assert.deepEqual(
    resolveVersionExpectations(['--expected-version', '0.3.0', '--expected-commit=789abc'], { RDTOOLS_BUILD_COMMIT: 'abc123', RDTOOLS_VERIFY_EXPECTED_VERSION: '0.2.0' }),
    { expectedVersion: '0.3.0', expectedCommit: '789abc' });
  assert.throws(() => resolveVersionExpectations(['--expected-version'], {}), /requires a value/);
  assert.throws(() => resolveVersionExpectations(['--expected-commit', '--expected-version', '1'], {}), /requires a value/);
  assert.throws(() => resolveVersionExpectations(['--other'], {}), /unknown argument/);
});

test('legacy version surface stays valid without an expected version', () => {
  const legacy = versionSurface({ versionJson: { version: undefined } });
  delete legacy.versionJson.version;
  assert.doesNotThrow(() => assertVersionSurface(legacy, { expectedVersion: '', expectedCommit: 'abc123' }));
});

test('explicit expected version is asserted on /health and /version.json while the contract version stays independent', () => {
  const surface = versionSurface({ health: { version: '0.2.0' }, versionJson: { version: '0.2.0' } });
  assert.doesNotThrow(() => assertVersionSurface(surface, { expectedVersion: '0.2.0', expectedCommit: 'abc123' }));
  assert.throws(() => assertVersionSurface(surface, { expectedVersion: '0.3.0', expectedCommit: 'abc123' }), /\/health version/);
  assert.throws(() => assertVersionSurface(versionSurface({ health: { version: '0.2.0' }, versionJson: { version: '0.3.0' } }), { expectedVersion: '0.2.0', expectedCommit: 'abc123' }), /\/version.json version/);
  const missing = versionSurface({ health: { version: '0.2.0' } });
  delete missing.versionJson.version;
  assert.throws(() => assertVersionSurface(missing, { expectedVersion: '0.2.0', expectedCommit: 'abc123' }), /\/version.json must expose version/);
});

test('commit mismatch and missing contract fields are rejected', () => {
  assert.throws(() => assertVersionSurface(versionSurface({ healthVersion: { commit: 'wrong' } }), { expectedVersion: '', expectedCommit: 'abc123' }), /\/health\/version commit/);
  assert.throws(() => assertVersionSurface(versionSurface({ versionJson: { commit: 'wrong' } }), { expectedVersion: '', expectedCommit: 'abc123' }), /\/version.json commit/);
  assert.throws(() => assertVersionSurface(versionSurface({ health: { components: null } }), { expectedVersion: '', expectedCommit: 'abc123' }), /\/health components/);
  assert.throws(() => assertVersionSurface(versionSurface({ health: { status: '' } }), { expectedVersion: '', expectedCommit: 'abc123' }), /\/health status/);
  assert.throws(() => assertVersionSurface(versionSurface({ openapi: { info: {} } }), { expectedVersion: '', expectedCommit: 'abc123' }), /OpenAPI contract version/);
  assert.throws(() => assertVersionSurface(versionSurface({ openapi: { paths: {} } }), { expectedVersion: '', expectedCommit: 'abc123' }), /OpenAPI paths/);
});
