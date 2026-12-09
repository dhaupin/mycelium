import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CLI = path.join(ROOT, 'integrations/vant/bin/mycelium-db.js');
const require = createRequire(import.meta.url);
const { compileWhere } = require(path.join(ROOT, 'integrations/vant/lib/payload-filter.js'));
const FIXTURE_DIR = path.join(ROOT, 'labs/data/succession_node');
const fixture = JSON.parse(
  fs.readFileSync(path.join(FIXTURE_DIR, 'fixture.json'), 'utf8')
);
const singlePath = path.join(FIXTURE_DIR, fixture.single.file);
const shardDir = path.dirname(path.join(FIXTURE_DIR, fixture.sharded.manifest));
const query = JSON.stringify(fixture.queries.find((entry) => entry.name === 'row-000').vector);

function run(...args) {
  return spawnSync(process.execPath, [CLI, ...args], { encoding: 'utf8' });
}

function runJson(...args) {
  const result = run(...args, '--json');
  return { ...result, body: JSON.parse(result.stdout || result.stderr) };
}

test('single-snapshot --where filters before top-k', () => {
  const { status, body } = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--k',
    '3',
    '--where',
    '{"id":"doc-0127"}'
  );
  assert.equal(status, 0);
  assert.equal(body.kind, 'single');
  assert.deepEqual(body.where, { id: 'doc-0127' });
  assert.deepEqual(body.results.map((hit) => hit.key), ['doc-0127']);
});

test('single-snapshot filter operators and missing fields', () => {
  const inBucket = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--k',
    '5',
    '--where',
    '{"bucket":{"$in":[0,6]}}'
  );
  assert.equal(inBucket.status, 0);
  assert.equal(inBucket.body.results.length, 5);
  assert.ok(inBucket.body.results.every((hit) => [0, 6].includes(hit.payload.bucket)));

  const andMatch = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--k',
    '5',
    '--where',
    '{"$and":[{"bucket":2},{"id":{"$in":["doc-0002"]}}]}'
  );
  assert.equal(andMatch.status, 0);
  assert.deepEqual(andMatch.body.results.map((hit) => hit.key), ['doc-0002']);

  const missing = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--k',
    '3',
    '--where',
    '{"nope":{"$exists":false}}'
  );
  assert.equal(missing.status, 0);
  assert.equal(missing.body.results.length, 3);
});

test('sharded search filters before global top-k', () => {
  const { status, body } = runJson(
    'search',
    shardDir,
    '--vector',
    query,
    '--k',
    '3',
    '--where',
    '{"id":"doc-0127"}'
  );
  assert.equal(status, 0);
  assert.equal(body.kind, 'sharded');
  assert.equal(body.count, fixture.sharded.count);
  assert.deepEqual(body.results.map((hit) => hit.key), ['doc-0127']);
  assert.equal(body.results[0].payload.bucket, 1);
});

test('where omitted keeps the unfiltered result', () => {
  const expected = fixture.single.top_k.find((entry) => entry.query === 'row-000');
  const { status, body } = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--k',
    String(fixture.top_k)
  );
  assert.equal(status, 0);
  assert.equal(body.where, null);
  assert.deepEqual(body.results.map((hit) => hit.key), expected.ids);
});

test('invalid where JSON and operators exit 2', () => {
  const badJson = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--where',
    '{'
  );
  assert.equal(badJson.status, 2);
  assert.equal(badJson.body.code, 2);
  assert.match(badJson.body.error, /valid JSON/);

  const badOperator = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--where',
    '{"bucket":{"$bogus":1}}'
  );
  assert.equal(badOperator.status, 2);
  assert.match(badOperator.body.error, /unknown filter operator/);

  const badExists = runJson(
    'search',
    singlePath,
    '--vector',
    query,
    '--where',
    '{"bucket":{"$exists":1}}'
  );
  assert.equal(badExists.status, 2);
  assert.match(badExists.body.error, /\$exists needs a boolean/);
});

test('filter module deep-equals JSON values and fails missing fields closed', () => {
  assert.equal(compileWhere({ meta: { tag: 'a' } })({ meta: { tag: 'a' } }), true);
  assert.equal(compileWhere({ meta: { tag: 'a' } })({ meta: { tag: 'b' } }), false);
  assert.equal(
    compileWhere({ meta: { $in: [{ tag: 'a' }] } })({ meta: { tag: 'a' } }),
    true
  );
  assert.equal(compileWhere({ missing: { $ne: 1 } })({}), false);
  assert.equal(compileWhere({ missing: { $nin: [1] } })({}), false);
  assert.equal(compileWhere({ missing: { $exists: false } })({}), true);
  assert.equal(compileWhere({ value: { $gt: 1 } })({ value: '2' }), false);
});
