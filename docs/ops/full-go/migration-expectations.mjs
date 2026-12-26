// Expectations for the migration status the compose stack reports.
//
// The expected revisions and heads come from the version-controlled migration
// graph (backend-go/internal/migrate/graph.json), the same file the Go binary
// embeds, so a new migration never leaves a stale number behind here. Anything
// missing, duplicated, dangling or cyclic is rejected instead of tolerated.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export const defaultGraphPath = fileURLToPath(new URL('../../../backend-go/internal/migrate/graph.json', import.meta.url));

export function expectedMigrations(revisions) {
  assert.ok(Array.isArray(revisions) && revisions.length > 0, 'migration graph must be a non-empty array');
  const parents = new Map();
  for (const revision of revisions) {
    assert.ok(revision && typeof revision === 'object' && !Array.isArray(revision), 'migration graph entry must be an object');
    const { id } = revision;
    assert.ok(typeof id === 'string' && id.length > 0, 'migration graph entry must have a non-empty id');
    assert.ok(!parents.has(id), `duplicate migration revision ${id}`);
    const list = revision.parents ?? [];
    assert.ok(Array.isArray(list), `migration revision ${id} must list parents as an array`);
    for (const parent of list) {
      assert.ok(typeof parent === 'string' && parent.length > 0, `migration revision ${id} has an invalid parent`);
      assert.notEqual(parent, id, `migration revision ${id} is its own parent`);
    }
    assert.equal(new Set(list).size, list.length, `migration revision ${id} lists a parent twice`);
    parents.set(id, list);
  }
  for (const [id, list] of parents) {
    for (const parent of list) {
      assert.ok(parents.has(parent), `migration revision ${id} names unknown parent ${parent}`);
    }
  }
  // Depth-first walk: a cycle is a broken graph, not an ordering quirk.
  const state = new Map();
  const visit = (id) => {
    if (state.get(id) === 'done') return;
    assert.notEqual(state.get(id), 'open', `migration graph has a cycle at ${id}`);
    state.set(id, 'open');
    for (const parent of parents.get(id)) visit(parent);
    state.set(id, 'done');
  };
  for (const id of parents.keys()) visit(id);
  const referenced = new Set([...parents.values()].flat());
  const heads = [...parents.keys()].filter((id) => !referenced.has(id)).sort();
  assert.ok(heads.length > 0, 'migration graph has no head revision');
  return { ids: [...parents.keys()].sort(), heads };
}

export function loadGraph(path = defaultGraphPath) {
  const parsed = JSON.parse(readFileSync(path, 'utf8'));
  const { ids, heads } = expectedMigrations(parsed);
  return { ids, heads, count: ids.length };
}

const sorted = (values, label) => {
  assert.ok(Array.isArray(values), `${label} must be an array`);
  for (const value of values) assert.ok(typeof value === 'string' && value.length > 0, `${label} must hold revision ids`);
  assert.equal(new Set(values).size, values.length, `${label} lists a revision twice`);
  return [...values].sort();
};

// Compares what the running stack reported with what the graph requires.
export function assertMigrationStatus(status, graph) {
  assert.ok(status && typeof status === 'object', 'migration status JSON is missing');
  const supported = sorted(status.supported, 'migration supported');
  const heads = sorted(status.heads, 'migration heads');
  assert.equal(supported.length, graph.count, `migration supported count ${supported.length} != graph ${graph.count}`);
  assert.deepEqual(supported, graph.ids, 'migration supported revisions differ from the migration graph');
  assert.deepEqual(heads, graph.heads, 'migration heads differ from the migration graph');
  return { count: supported.length, heads };
}
