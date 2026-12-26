import assert from 'node:assert/strict';
import test from 'node:test';
import { assertMigrationStatus, expectedMigrations, loadGraph } from './migration-expectations.mjs';

test('the committed migration graph yields its own count and head', () => {
  const graph = loadGraph();
  assert.ok(graph.count > 0);
  assert.deepEqual(graph.heads, ['20261225_0050']);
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
