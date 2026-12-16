import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CLI = path.join(ROOT, 'integrations/vant/bin/mycelium-db.js');
const FIXTURE_DIR = path.join(ROOT, 'labs/data/succession_node');
const fixture = JSON.parse(
  fs.readFileSync(path.join(FIXTURE_DIR, 'fixture.json'), 'utf8')
);
const singlePath = path.join(FIXTURE_DIR, fixture.single.file);
const shardDir = path.dirname(path.join(FIXTURE_DIR, fixture.sharded.manifest));
const basePath = path.join(ROOT, 'labs/data/codec_golden/packed_e8_base.mycs');

function runCli(...args) {
  const result = spawnSync(process.execPath, [CLI, ...args], { encoding: 'utf8' });
  assert.equal(result.error, undefined, `spawn failed: ${result.error}`);
  return result;
}

function runJson(...args) {
  const result = runCli(...args, '--json');
  return { ...result, body: JSON.parse(result.stdout || result.stderr) };
}

function queryVector(name) {
  const query = fixture.queries.find((entry) => entry.name === name);
  assert.ok(query, `fixture is missing query ${name}`);
  return JSON.stringify(query.vector);
}

function assertVectorsClose(actual, expected, tolerance = 1e-6) {
  assert.equal(actual.length, expected.length);
  actual.forEach((value, index) => {
    assert.ok(
      Math.abs(value - expected[index]) <= tolerance,
      `vector ${index} drifted: ${value} vs ${expected[index]}`
    );
  });
}

function scratch(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-db-cli-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

function copyShards(t) {
  const directory = scratch(t);
  const copy = path.join(directory, 'shards');
  fs.cpSync(shardDir, copy, { recursive: true });
  return copy;
}

test('inspect --json reports count, dim, codec, checksum, and bytes', () => {
  const { status, body } = runJson('inspect', singlePath);
  assert.equal(status, 0);
  assert.equal(body.count, fixture.single.count);
  assert.equal(body.dim, fixture.single.dim);
  assert.equal(body.codec, fixture.single.codec);
  assert.equal(body.checksum, 'sha256');
  assert.equal(body.bytes, fixture.single.file_bytes);
  assert.equal(body.base_bits, fixture.single.base_bits);
  assert.equal(body.residual_bits, fixture.single.residual_bits);
});

test('inspect and search read a packed-e8 snapshot', () => {
  const inspected = runJson('inspect', basePath);
  assert.equal(inspected.status, 0);
  assert.equal(inspected.body.codec, 'packed-e8');
  assert.equal(inspected.body.count, 6);
  assert.equal(inspected.body.dim, 24);
  assert.equal(inspected.body.bits, 6);

  const fetched = runJson('get', basePath, '--key', 'base-0');
  assert.equal(fetched.status, 0);
  const searched = runJson(
    'search',
    basePath,
    '--vector',
    JSON.stringify(fetched.body.vector),
    '--k',
    '1'
  );
  assert.equal(searched.status, 0);
  assert.equal(searched.body.results[0].key, 'base-0');
});

test('inspect human output stays concise', () => {
  const { status, stdout } = runCli('inspect', singlePath);
  assert.equal(status, 0);
  assert.match(stdout, /^file: /m);
  assert.match(stdout, /^count: 128$/m);
  assert.match(stdout, /^dim: 64$/m);
  assert.match(stdout, /^codec: packed-residual-e8$/m);
  assert.match(stdout, /^checksum: sha256$/m);
  assert.match(stdout, new RegExp(`^bytes: ${fixture.single.file_bytes}$`, 'm'));
  assert.doesNotMatch(stdout, /[{}]/);
});

test('search --json returns the ranked key, distance, and payload', () => {
  const expected = fixture.single.top_k.find((entry) => entry.query === 'row-000');
  assert.ok(expected);
  const { status, body } = runJson(
    'search',
    singlePath,
    '--vector',
    queryVector('row-000'),
    '--k',
    String(fixture.top_k)
  );
  assert.equal(status, 0);
  assert.equal(body.k, fixture.top_k);
  assert.equal(body.results.length, expected.ids.length);
  assert.deepEqual(body.results.map((hit) => hit.key), expected.ids);
  body.results.forEach((hit, index) => {
    assert.ok(
      Math.abs(hit.distance - expected.distances[index]) < 1e-4,
      `distance ${index} drifted: ${hit.distance} vs ${expected.distances[index]}`
    );
    assert.ok(hit.payload && typeof hit.payload === 'object');
  });
  assert.equal(body.results[0].payload.id, expected.ids[0]);
  assert.equal(body.results[0].payload.text, 'record 0 for succession');
  for (let index = 1; index < body.results.length; index += 1) {
    assert.ok(body.results[index - 1].distance <= body.results[index].distance);
  }
});

test('search human output ranks the top hit first', () => {
  const expected = fixture.single.top_k.find((entry) => entry.query === 'row-000');
  const { status, stdout } = runCli(
    'search',
    singlePath,
    `--vector=${queryVector('row-000')}`,
    `--k=${fixture.top_k}`
  );
  assert.equal(status, 0);
  const lines = stdout.trim().split('\n');
  assert.match(lines[0], /^file: /);
  assert.match(lines[1], /^k: 5 count: 128 dim: 64$/);
  assert.match(lines[2], new RegExp(`^1\\. ${expected.ids[0]}  distance=`));
  assert.match(lines[2], /record 0 for succession$/);
});

test('verify --json accepts the committed snapshot', () => {
  const { status, body } = runJson('verify', singlePath);
  assert.equal(status, 0);
  assert.equal(body.ok, true);
  assert.equal(body.verified, true);
  assert.equal(body.count, fixture.single.count);
  assert.equal(body.checksum, 'sha256');
});

test('inspect-shards --json validates the manifest and every shard checksum', () => {
  const { status, body } = runJson('inspect-shards', shardDir);
  assert.equal(status, 0);
  assert.equal(body.ok, true);
  assert.equal(body.schema, fixture.sharded.schema);
  assert.equal(body.shard_count, fixture.sharded.shard_count);
  assert.equal(body.count, fixture.sharded.count);
  assert.equal(body.dim, fixture.sharded.dim);
  assert.equal(body.lane_visibility, 'public');
  assert.equal(body.shards.length, fixture.sharded.shards.length);
  body.shards.forEach((shard, index) => {
    const expected = fixture.sharded.shards[index];
    assert.equal(shard.id, expected.id);
    assert.equal(shard.file, expected.file);
    assert.equal(shard.count, expected.count);
    assert.equal(shard.bytes, expected.file_bytes);
    assert.equal(shard.codec, expected.codec);
    assert.equal(shard.code_nbytes, expected.code_nbytes);
    assert.equal(shard.lane_visibility, 'public');
    assert.equal(shard.checksum, 'sha256');
  });
});

test('inspect-shards human output lists each shard', () => {
  const { status, stdout } = runCli('inspect-shards', shardDir);
  assert.equal(status, 0);
  assert.match(stdout, /^schema: mycelium-shard-portable@1$/m);
  assert.match(stdout, /^shards: 4$/m);
  assert.match(stdout, /^lane_visibility: public$/m);
  assert.match(
    stdout,
    /^0 {2}shard-000\.mycs {2}count=45 {2}bytes=5672 {2}visibility=public$/m
  );
});

test('missing arguments exit 2', () => {
  assert.equal(runCli().status, 2);
  assert.equal(runCli('inspect').status, 2);
  assert.equal(runCli('verify').status, 2);
  assert.equal(runCli('search', singlePath, '--k', '5').status, 2);
  assert.equal(runCli('inspect-shards').status, 2);
  assert.equal(runCli('search', singlePath, '--vector').status, 2);
});

test('unknown commands and options exit 2', () => {
  assert.equal(runCli('drop', singlePath).status, 2);
  assert.equal(runCli('inspect', singlePath, '--force').status, 2);
  assert.equal(runCli('inspect', singlePath, 'extra').status, 2);
});

test('bad vectors and k values exit 2', () => {
  const wrongDim = JSON.stringify([0.1, 0.2, 0.3]);
  assert.equal(runCli('search', singlePath, '--vector', 'not-json', '--k', '3').status, 2);
  assert.equal(runCli('search', singlePath, '--vector', '{"a":1}', '--k', '3').status, 2);
  assert.equal(runCli('search', singlePath, '--vector', wrongDim, '--k', '3').status, 2);
  assert.equal(
    runCli('search', singlePath, '--vector', queryVector('row-000'), '--k', '0').status,
    2
  );
  assert.equal(
    runCli('search', singlePath, '--vector', queryVector('row-000'), '--k', 'two').status,
    2
  );
});

test('missing files and directories exit 3', (t) => {
  const missing = path.join(scratch(t), 'absent.mycs');
  const inspect = runJson('inspect', missing);
  assert.equal(inspect.status, 3);
  assert.equal(inspect.body.ok, false);
  assert.equal(inspect.body.code, 3);
  assert.match(inspect.body.error, /not found/);

  const shards = runJson('inspect-shards', `${missing}-shards`);
  assert.equal(shards.status, 3);
  assert.equal(shards.body.code, 3);
});

test('a corrupt snapshot fails integrity with 5', (t) => {
  const directory = scratch(t);
  const corrupt = path.join(directory, 'corrupt.mycs');
  const raw = fs.readFileSync(singlePath);
  raw[raw.length - 1] ^= 0xff;
  fs.writeFileSync(corrupt, raw);

  const { status, body } = runJson('verify', corrupt);
  assert.equal(status, 5);
  assert.equal(body.ok, false);
  assert.equal(body.code, 5);
  assert.match(body.error, /checksum mismatch/i);
});

test('a truncated snapshot fails integrity with 5', (t) => {
  const directory = scratch(t);
  const truncated = path.join(directory, 'truncated.mycs');
  const raw = fs.readFileSync(singlePath);
  fs.writeFileSync(truncated, raw.subarray(0, raw.length - 8));

  const { status, body } = runJson('inspect', truncated);
  assert.equal(status, 5);
  assert.equal(body.code, 5);
  assert.match(body.error, /truncated/i);
});

test('a non-mycelium file fails integrity with 5', (t) => {
  const directory = scratch(t);
  const foreign = path.join(directory, 'foreign.mycs');
  fs.writeFileSync(foreign, 'not a mycelium snapshot');
  const { status, body } = runJson('verify', foreign);
  assert.equal(status, 5);
  assert.match(body.error, /not a mycelium portable snapshot/i);
});

test('a tampered shard fails before fanout with 5', (t) => {
  const copy = copyShards(t);
  const target = path.join(copy, fixture.sharded.shards[2].file);
  const raw = fs.readFileSync(target);
  raw[raw.length - 1] ^= 0xff;
  fs.writeFileSync(target, raw);

  const { status, body } = runJson('inspect-shards', copy);
  assert.equal(status, 5);
  assert.equal(body.code, 5);
  assert.match(body.error, /checksum mismatch/i);
});

test('a missing shard file exits 3', (t) => {
  const copy = copyShards(t);
  fs.rmSync(path.join(copy, fixture.sharded.shards[1].file));
  const { status, body } = runJson('inspect-shards', copy);
  assert.equal(status, 3);
  assert.match(body.error, /missing shard/i);
});

test('a tampered manifest fails integrity with 5', (t) => {
  const copy = copyShards(t);
  const manifestPath = path.join(copy, 'manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  manifest.shards[0].count += 1;
  fs.writeFileSync(manifestPath, JSON.stringify(manifest));

  const { status, body } = runJson('inspect-shards', copy);
  assert.equal(status, 5);
  assert.match(body.error, /count/i);
});

test('an unsupported shard manifest schema fails with 5', (t) => {
  const copy = copyShards(t);
  const manifestPath = path.join(copy, 'manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  manifest.schema = 'mycelium-shard-portable@0';
  fs.writeFileSync(manifestPath, JSON.stringify(manifest));

  const { status, body } = runJson('inspect-shards', copy);
  assert.equal(status, 5);
  assert.match(body.error, /unsupported schema/i);
});

test('--help exits 0 and prints usage', () => {
  const { status, stdout } = runCli('--help');
  assert.equal(status, 0);
  assert.match(stdout, /mycelium-db inspect FILE/);
  assert.match(stdout, /inspect-shards DIR/);
});

test('--version exits 0 and prints the package version', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
  const { status, stdout } = runCli('--version');
  assert.equal(status, 0);
  assert.equal(stdout.trim(), pkg.version);
});

test('scan --json returns key-ordered pages for a single snapshot', () => {
  const expected = [...fixture.single.keys].sort();
  const { status, body } = runJson('scan', singlePath, '--limit', '3');
  assert.equal(status, 0);
  assert.equal(body.kind, 'single');
  assert.equal(body.count, fixture.single.count);
  assert.equal(body.dim, fixture.single.dim);
  assert.deepEqual(body.results.map((item) => item.key), expected.slice(0, 3));
  assert.equal(body.has_more, true);
  assert.equal(body.next_after, expected[2]);
  assert.equal(body.results[0].payload.id, expected[0]);
  assert.equal(body.results[0].vector, undefined);
});

test('scan prefix, filter, and after cursor compose', () => {
  const expected = [...fixture.single.keys]
    .filter((key) => key.startsWith('doc-01'))
    .filter((key) => fixture.single.payloads[fixture.single.keys.indexOf(key)].bucket === 2)
    .sort();
  const first = runJson('scan', singlePath, '--prefix', 'doc-01', '--where', '{"bucket":2}', '--limit', '1');
  assert.equal(first.status, 0);
  assert.deepEqual(first.body.results.map((item) => item.key), expected.slice(0, 1));
  assert.equal(first.body.has_more, true);
  assert.equal(first.body.next_after, expected[0]);
  const second = runJson(
    'scan',
    singlePath,
    '--prefix',
    'doc-01',
    '--where',
    '{"bucket":2}',
    '--limit',
    '10',
    '--after',
    first.body.next_after
  );
  assert.equal(second.status, 0);
  assert.deepEqual(second.body.results.map((item) => item.key), expected.slice(1));
});

test('scan explicit half-open key range composes with count', () => {
  const expected = [...fixture.single.keys].sort();
  const start = expected[2];
  const end = expected[5];
  const { status, body } = runJson('scan', singlePath, '--start', start, '--end', end);
  assert.equal(status, 0);
  assert.equal(body.start, start);
  assert.equal(body.end, end);
  assert.deepEqual(body.results.map((item) => item.key), expected.slice(2, 5));
  const counted = runJson('count', singlePath, '--start', start, '--end', end);
  assert.equal(counted.status, 0);
  assert.equal(counted.body.count, 3);
  assert.equal(counted.body.start, start);
  assert.equal(counted.body.end, end);
});

test('scan reverse and vectors work', () => {
  const expected = [...fixture.single.keys].sort().reverse();
  const { status, body } = runJson('scan', singlePath, '--limit', '2', '--reverse', '--vectors');
  assert.equal(status, 0);
  assert.deepEqual(body.results.map((item) => item.key), expected.slice(0, 2));
  assert.equal(body.results[0].vector.length, fixture.single.dim);
  assert.ok(body.results[0].vector.every((value) => Number.isFinite(value)));
});

test('scan sharded directory merges keys in global order', () => {
  const expected = [...fixture.sharded.keys].sort();
  const { status, body } = runJson('scan', shardDir, '--limit', '5');
  assert.equal(status, 0);
  assert.equal(body.kind, 'sharded');
  assert.equal(body.count, fixture.sharded.count);
  assert.equal(body.shard_count, fixture.sharded.shard_count);
  assert.deepEqual(body.results.map((item) => item.key), expected.slice(0, 5));
  assert.equal(new Set(body.results.map((item) => item.key)).size, body.results.length);
});

test('scan human output reports the page', () => {
  const { status, stdout } = runCli('scan', singlePath, '--limit', '1');
  assert.equal(status, 0);
  assert.match(stdout, /^file: /m);
  assert.match(stdout, /^scan: 1 records has_more=true/m);
  assert.match(stdout, /^doc-0000 {2}/m);
});

test('scan validation failures exit 2', () => {
  assert.equal(runCli('scan').status, 2);
  assert.equal(runCli('scan', singlePath, '--where', '{').status, 2);
  assert.equal(runCli('scan', singlePath, '--where', '{"bucket":{"$bogus":1}}').status, 2);
  assert.equal(runCli('scan', singlePath, '--limit', '0').status, 2);
});

function copySingle(t) {
  const directory = scratch(t);
  const copy = path.join(directory, 'single.mycs');
  fs.copyFileSync(singlePath, copy);
  return copy;
}

function vector() {
  return JSON.stringify(fixture.queries[0].vector);
}

test('put creates and replaces a key in a single snapshot', (t) => {
  const file = copySingle(t);
  const created = runJson(
    'put',
    file,
    '--key',
    'new-1',
    '--vector',
    vector(),
    '--payload',
    '{"bucket":2,"text":"new"}'
  );
  assert.equal(created.status, 0);
  assert.equal(created.body.created, true);
  assert.equal(created.body.count, fixture.single.count + 1);
  assert.equal(created.body.mode, 'full');

  const replaced = runJson(
    'put',
    file,
    '--key',
    'new-1',
    '--vector',
    vector(),
    '--payload',
    '{"bucket":2,"text":"replaced"}'
  );
  assert.equal(replaced.status, 0);
  assert.equal(replaced.body.created, false);
  assert.equal(replaced.body.count, fixture.single.count + 1);

  const scanned = runJson('scan', file, '--prefix', 'new-1');
  assert.deepEqual(scanned.body.results.map((item) => item.key), ['new-1']);
  assert.equal(scanned.body.results[0].payload.text, 'replaced');
});

test('delete and delete-many update counts and ignore missing keys', (t) => {
  const file = copySingle(t);
  const deleted = runJson('delete', file, '--key', fixture.single.keys[0]);
  assert.equal(deleted.status, 0);
  assert.equal(deleted.body.deleted, true);
  assert.equal(deleted.body.count, fixture.single.count - 1);

  const missing = runJson('delete', file, '--key', 'missing-key');
  assert.equal(missing.status, 0);
  assert.equal(missing.body.deleted, false);
  assert.equal(missing.body.mode, 'unchanged');

  const batch = runJson(
    'delete-many',
    file,
    '--keys',
    JSON.stringify(fixture.single.keys.slice(1, 4).concat(['missing-key']))
  );
  assert.equal(batch.status, 0);
  assert.equal(batch.body.deleted, 3);
  assert.equal(batch.body.count, fixture.single.count - 4);
});

test('compare-and-set and delete-if match Python semantics', (t) => {
  const file = copySingle(t);
  const create = runJson(
    'compare-and-set',
    file,
    '--key',
    'cas-1',
    '--vector',
    vector(),
    '--payload',
    '{"state":"draft"}',
    '--create'
  );
  assert.equal(create.status, 0);
  assert.equal(create.body.updated, true);

  const mismatch = runJson(
    'compare-and-set',
    file,
    '--key',
    'cas-1',
    '--vector',
    vector(),
    '--payload',
    '{"state":"ready"}',
    '--expected-payload',
    '{"state":"wrong"}'
  );
  assert.equal(mismatch.status, 0);
  assert.equal(mismatch.body.updated, false);
  assert.equal(mismatch.body.mode, 'unchanged');

  const updated = runJson(
    'compare-and-set',
    file,
    '--key',
    'cas-1',
    '--vector',
    vector(),
    '--payload',
    '{"state":"ready"}',
    '--expected-payload',
    '{"state":"draft"}'
  );
  assert.equal(updated.status, 0);
  assert.equal(updated.body.updated, true);

  const deleted = runJson(
    'delete-if',
    file,
    '--key',
    'cas-1',
    '--expected-payload',
    '{"state":"ready"}'
  );
  assert.equal(deleted.status, 0);
  assert.equal(deleted.body.deleted, true);
  assert.equal(deleted.body.count, fixture.single.count);
});

test('compare-and-set can compare the decoded vector', (t) => {
  const file = copySingle(t);
  assert.equal(
    runJson('put', file, '--key', 'vec-1', '--vector', vector(), '--payload', '{"v":1}').status,
    0
  );
  const scanned = runJson('scan', file, '--prefix', 'vec-1', '--vectors');
  const expected = JSON.stringify(scanned.body.results[0].vector);
  const updated = runJson(
    'compare-and-set',
    file,
    '--key',
    'vec-1',
    '--vector',
    vector(),
    '--payload',
    '{"v":2}',
    '--expected-vector',
    expected
  );
  assert.equal(updated.status, 0);
  assert.equal(updated.body.updated, true);
});

test('Node write validation failures exit 2', (t) => {
  const file = copySingle(t);
  assert.equal(runCli('put', file, '--key', 'x').status, 2);
  assert.equal(runCli('put', file, '--key', 'x', '--vector', '[1,2]').status, 2);
  assert.equal(runCli('delete', file).status, 2);
  assert.equal(runCli('delete-many', file, '--keys', '{').status, 2);
  assert.equal(runCli('delete-many', file, '--keys', '{"a":1}').status, 2);
  assert.equal(runCli('delete-if', file, '--key', 'x').status, 2);
  assert.equal(runCli('put', shardDir, '--key', 'x', '--vector', vector()).status, 2);
});

test('put-many writes JSON and JSONL batches in one save', (t) => {
  const file = copySingle(t);
  const directory = scratch(t);
  const batch = path.join(directory, 'batch.jsonl');
  fs.writeFileSync(
    batch,
    [
      JSON.stringify({ key: 'batch-1', vector: fixture.queries[0].vector, payload: { n: 1 } }),
      JSON.stringify({ id: 'batch-2', vector: fixture.queries[1].vector, payload: { n: 2 } }),
      JSON.stringify({ key: fixture.single.keys[0], vector: fixture.queries[2].vector, payload: { n: 3 } })
    ].join('\n')
  );
  const written = runJson('put-many', file, '--file', batch);
  assert.equal(written.status, 0);
  assert.equal(written.body.written, 3);
  assert.equal(written.body.count, fixture.single.count + 2);
  assert.equal(written.body.mode, 'full');

  const scanned = runJson('scan', file, '--prefix', 'batch-');
  assert.deepEqual(scanned.body.results.map((item) => item.key), ['batch-1', 'batch-2']);
  assert.deepEqual(
    scanned.body.results.map((item) => item.payload.n),
    [1, 2]
  );

  const wrapped = path.join(directory, 'batch.json');
  fs.writeFileSync(
    wrapped,
    JSON.stringify({ items: [{ key: 'batch-3', vector: fixture.queries[0].vector }] })
  );
  const one = runJson('put-many', file, '--file', wrapped);
  assert.equal(one.status, 0);
  assert.equal(one.body.written, 1);
});

test('put-many validation failures exit 2', (t) => {
  const file = copySingle(t);
  const directory = scratch(t);
  const duplicate = path.join(directory, 'duplicate.json');
  fs.writeFileSync(
    duplicate,
    JSON.stringify([
      { key: 'x', vector: fixture.queries[0].vector },
      { key: 'x', vector: fixture.queries[1].vector }
    ])
  );
  assert.equal(runCli('put-many', file, '--file', duplicate).status, 2);
  const unknown = path.join(directory, 'unknown.json');
  fs.writeFileSync(unknown, JSON.stringify([{ key: 'x', vector: [], extra: 1 }]));
  assert.equal(runCli('put-many', file, '--file', unknown).status, 2);
  assert.equal(runCli('put-many', file).status, 2);
});

test('delete-prefix deletes in key order with an optional limit', (t) => {
  const file = copySingle(t);
  const before = runJson('scan', file, '--limit', '1000').body.results.map((item) => item.key);
  const expected = before.filter((key) => key.startsWith('doc-00')).sort();
  assert.ok(expected.length > 3);

  const first = runJson('delete-prefix', file, '--prefix', 'doc-00', '--limit', '3');
  assert.equal(first.status, 0);
  assert.equal(first.body.deleted, 3);
  assert.equal(first.body.count, fixture.single.count - 3);
  const afterFirst = runJson('scan', file, '--limit', '1000').body.results.map(
    (item) => item.key
  );
  for (const key of expected.slice(0, 3)) assert.ok(!afterFirst.includes(key));
  for (const key of expected.slice(3)) assert.ok(afterFirst.includes(key));

  const rest = runJson('delete-prefix', file, '--prefix', 'doc-00');
  assert.equal(rest.status, 0);
  assert.equal(rest.body.deleted, expected.length - 3);
  assert.equal(rest.body.count, fixture.single.count - expected.length);
});

test('clear deletes every key and is idempotent', (t) => {
  const file = copySingle(t);
  const cleared = runJson('clear', file);
  assert.equal(cleared.status, 0);
  assert.equal(cleared.body.deleted, fixture.single.count);
  assert.equal(cleared.body.count, 0);
  assert.deepEqual(runJson('scan', file).body.results, []);

  const again = runJson('clear', file);
  assert.equal(again.status, 0);
  assert.equal(again.body.deleted, 0);
  assert.equal(again.body.mode, 'unchanged');
});

test('delete-prefix and clear reject bad options', (t) => {
  const file = copySingle(t);
  assert.equal(runCli('delete-prefix', file).status, 2);
  assert.equal(runCli('delete-prefix', file, '--prefix', 'doc-', '--limit', '0').status, 2);
  assert.equal(runCli('delete-prefix', file, '--prefix', 'doc-', '--limit', 'x').status, 2);
});

test('get reads one record and reports a missing key', () => {
  const key = fixture.single.keys[0];
  const { status, body } = runJson('get', singlePath, '--key', key);
  assert.equal(status, 0);
  assert.equal(body.key, key);
  assert.equal(body.found, true);
  assert.equal(body.dim, fixture.single.dim);
  assert.equal(body.count, fixture.single.count);
  assert.equal(body.vector.length, fixture.single.dim);
  assert.equal(body.payload.id, key);

  const missing = runJson('get', singlePath, '--key', 'missing');
  assert.equal(missing.status, 3);
  assert.equal(missing.body.code, 3);
  assert.match(missing.body.error, /key not found/);
});

test('get-many preserves input order, duplicates, and misses', () => {
  const [first, second] = fixture.single.keys;
  const { status, body } = runJson(
    'get-many',
    singlePath,
    '--keys',
    JSON.stringify([second, 'missing', first, second])
  );
  assert.equal(status, 0);
  assert.equal(body.requested, 4);
  assert.equal(body.found, 3);
  assert.deepEqual(
    body.results.map((item) => item.key),
    [second, 'missing', first, second]
  );
  assert.deepEqual(
    body.results.map((item) => item.found),
    [true, false, true, true]
  );
  assert.equal(body.results[0].payload.id, second);
  assert.equal(body.results[1].vector, null);
  assert.equal(body.results[1].payload, null);
  assert.equal(body.results[0].vector.length, fixture.single.dim);

  const human = runCli('get-many', singlePath, '--keys', JSON.stringify([first, 'missing']));
  assert.equal(human.status, 0);
  assert.match(human.stdout, /2 requested, 1 found/);
  assert.match(human.stdout, /missing: missing/);
});

test('get-many rejects bad key input and shard directories', () => {
  assert.equal(runCli('get-many', singlePath).status, 2);
  assert.equal(runCli('get-many', singlePath, '--keys', '["a",1]').status, 2);
  assert.equal(runCli('get-many', shardDir, '--keys', '["a"]').status, 2);
  assert.equal(runCli('get', shardDir, '--key', 'a').status, 2);
});

test('update merges payloads, replaces vectors, and preserves key order', (t) => {
  const file = copySingle(t);
  const key = fixture.single.keys[0];
  const before = runJson('get', file, '--key', key).body;
  const merged = runJson(
    'update',
    file,
    '--key',
    key,
    '--merge-payload',
    '{"state":"ready","attempts":2}'
  );
  assert.equal(merged.status, 0);
  assert.equal(merged.body.updated, true);
  assert.equal(merged.body.created, false);
  const afterMerge = runJson('get', file, '--key', key).body;
  assert.deepEqual(afterMerge.payload, {
    ...before.payload,
    state: 'ready',
    attempts: 2
  });
  assertVectorsClose(afterMerge.vector, before.vector);

  const otherVector = runJson('get', file, '--key', fixture.single.keys[1]).body.vector;
  const replaced = runJson(
    'update',
    file,
    '--key',
    key,
    '--vector',
    JSON.stringify(otherVector),
    '--payload',
    '{"state":"replaced"}'
  );
  assert.equal(replaced.status, 0);
  assert.equal(replaced.body.updated, true);
  const afterReplace = runJson('get', file, '--key', key).body;
  assertVectorsClose(afterReplace.vector, otherVector);
  assert.deepEqual(afterReplace.payload, { state: 'replaced' });
});

test('update creates only with a vector and validates options', (t) => {
  const file = copySingle(t);
  const missing = runJson('update', file, '--key', 'missing', '--payload', '{"x":1}');
  assert.equal(missing.status, 0);
  assert.equal(missing.body.updated, false);
  assert.equal(missing.body.mode, 'unchanged');

  const vector = runJson('get', file, '--key', fixture.single.keys[0]).body.vector;
  const created = runJson(
    'update',
    file,
    '--key',
    'created',
    '--vector',
    JSON.stringify(vector),
    '--merge-payload',
    '{"x":1}',
    '--create'
  );
  assert.equal(created.status, 0);
  assert.equal(created.body.created, true);
  assert.deepEqual(runJson('get', file, '--key', 'created').body.payload, { x: 1 });

  assert.equal(
    runJson('update', file, '--key', 'new', '--merge-payload', '{"x":1}', '--create').status,
    2
  );
  assert.equal(
    runJson('update', file, '--key', 'a', '--payload', '{}', '--merge-payload', '{}').status,
    2
  );
  assert.equal(runJson('update', file, '--key', 'a').status, 2);
  assert.equal(
    runJson('update', file, '--key', 'a', '--merge-payload', '[]').status,
    2
  );
});

test('batch applies mixed puts and deletes in order', (t) => {
  const file = copySingle(t);
  const directory = scratch(t);
  const ops = path.join(directory, 'ops.json');
  const key = fixture.single.keys[0];
  fs.writeFileSync(
    ops,
    JSON.stringify([
      {
        op: 'put',
        key: 'batch-new',
        vector: fixture.queries[0].vector,
        payload: { batch: true }
      },
      { op: 'delete', key },
      { op: 'delete', key: 'missing' }
    ])
  );
  const result = runJson('batch', file, '--file', ops);
  assert.equal(result.status, 0);
  assert.equal(result.body.written, 1);
  assert.equal(result.body.deleted, 1);
  assert.equal(result.body.count, fixture.single.count);
  assert.deepEqual(runJson('get', file, '--key', 'batch-new').body.payload, {
    batch: true
  });
  assert.equal(runJson('get', file, '--key', key).status, 3);

  const sequential = path.join(directory, 'sequential.json');
  fs.writeFileSync(
    sequential,
    JSON.stringify([
      { op: 'put', key: 'temporary', vector: fixture.queries[0].vector },
      { op: 'delete', key: 'temporary' }
    ])
  );
  const ordered = runJson('batch', file, '--file', sequential);
  assert.equal(ordered.status, 0);
  assert.equal(ordered.body.written, 1);
  assert.equal(ordered.body.deleted, 1);
  assert.equal(ordered.body.count, fixture.single.count);
  assert.equal(runJson('get', file, '--key', 'temporary').status, 3);
});

test('batch validates operations and no-ops cleanly', (t) => {
  const file = copySingle(t);
  const directory = scratch(t);
  const write = (name, value) => {
    const target = path.join(directory, name);
    fs.writeFileSync(target, JSON.stringify(value));
    return target;
  };

  const empty = runJson('batch', file, '--file', write('empty.json', []));
  assert.equal(empty.status, 0);
  assert.equal(empty.body.written, 0);
  assert.equal(empty.body.deleted, 0);
  assert.equal(empty.body.mode, 'unchanged');

  const missing = runJson(
    'batch',
    file,
    '--file',
    write('missing.json', [{ op: 'delete', key: 'no-such-key' }])
  );
  assert.equal(missing.status, 0);
  assert.equal(missing.body.deleted, 0);
  assert.equal(missing.body.mode, 'unchanged');

  const wrapped = runJson(
    'batch',
    file,
    '--file',
    write('wrapped.json', {
      items: [{ op: 'delete', key: 'no-such-key' }]
    })
  );
  assert.equal(wrapped.status, 0);

  assert.equal(
    runJson('batch', file, '--file', write('bad-op.json', [{ op: 'merge', key: 'a' }]))
      .status,
    2
  );
  assert.equal(
    runJson('batch', file, '--file', write('bad-key.json', [{ op: 'delete', key: '' }]))
      .status,
    2
  );
  assert.equal(
    runJson(
      'batch',
      file,
      '--file',
      write('bad-vector.json', [{ op: 'put', key: 'a', vector: [1, 2] }])
    ).status,
    2
  );
  assert.equal(runJson('batch', file).status, 2);
});

test('count filters payloads without changing the snapshot', (t) => {
  const file = copySingle(t);
  const bucket0 = fixture.single.payloads.filter((payload) => payload.bucket === 0).length;
  const atLeast4 = fixture.single.payloads.filter((payload) => payload.bucket >= 4).length;

  assert.equal(runJson('count', file).body.count, fixture.single.count);
  assert.equal(runJson('count', file, '--where', '{"bucket":0}').body.count, bucket0);
  assert.equal(
    runJson('count', file, '--where', '{"bucket":{"$gte":4}}').body.count,
    atLeast4
  );
  assert.equal(
    runJson('count', file, '--where', '{"bucket":{"$exists":false}}').body.count,
    0
  );
  assert.equal(runJson('count', file, '--where', '{"bucket":{"$bogus":1}}').status, 2);
  assert.equal(runJson('count', file, '--where', 'not-json').status, 2);
});

test('delete-where removes matching keys and is idempotent', (t) => {
  const file = copySingle(t);
  const bucket0 = fixture.single.payloads.filter((payload) => payload.bucket === 0).length;
  const result = runJson('delete-where', file, '--where', '{"bucket":0}');
  assert.equal(result.status, 0);
  assert.equal(result.body.deleted, bucket0);
  assert.equal(result.body.count, fixture.single.count - bucket0);
  assert.equal(result.body.mode, 'full');
  assert.equal(runJson('get', file, '--key', fixture.single.keys[0]).status, 3);
  assert.equal(runJson('count', file).body.count, fixture.single.count - bucket0);

  const again = runJson('delete-where', file, '--where', '{"bucket":0}');
  assert.equal(again.status, 0);
  assert.equal(again.body.deleted, 0);
  assert.equal(again.body.mode, 'unchanged');
  assert.equal(runJson('delete-where', file).status, 2);

  const human = runCli('delete-where', file, '--where', '{"bucket":1}');
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^deleted \d+ records \(\d+ remain\)$/m);
});

test('update-where merges or replaces payloads without changing vectors', (t) => {
  const file = copySingle(t);
  const first = fixture.single.keys[0];
  const second = fixture.single.keys[1];
  const beforeFirst = runJson('get', file, '--key', first).body.vector;
  const beforeSecond = runJson('get', file, '--key', second).body.vector;

  const merged = runJson(
    'update-where',
    file,
    '--where',
    '{"bucket":0}',
    '--merge-payload',
    '{"seen":true}'
  );
  assert.equal(merged.status, 0);
  assert.equal(merged.body.updated, 19);
  assert.equal(merged.body.count, fixture.single.count);
  const afterFirst = runJson('get', file, '--key', first).body;
  assert.equal(afterFirst.payload.seen, true);
  assertVectorsClose(afterFirst.vector, beforeFirst);

  const replaced = runJson(
    'update-where',
    file,
    '--where',
    '{"bucket":1}',
    '--payload',
    '{"kind":"top"}'
  );
  assert.equal(replaced.status, 0);
  assert.equal(replaced.body.updated, 19);
  const afterSecond = runJson('get', file, '--key', second).body;
  assert.deepEqual(afterSecond.payload, { kind: 'top' });
  assertVectorsClose(afterSecond.vector, beforeSecond);

  const missing = runJson(
    'update-where',
    file,
    '--where',
    '{"bucket":99}',
    '--payload',
    '{"kind":"top"}'
  );
  assert.equal(missing.status, 0);
  assert.equal(missing.body.updated, 0);
  assert.equal(missing.body.mode, 'unchanged');
});

test('update-where validates its options', (t) => {
  const file = copySingle(t);
  assert.equal(runJson('update-where', file, '--where', '{"bucket":0}').status, 2);
  assert.equal(
    runJson(
      'update-where',
      file,
      '--where',
      '{"bucket":0}',
      '--payload',
      '{}',
      '--merge-payload',
      '{}'
    ).status,
    2
  );
  assert.equal(
    runJson(
      'update-where',
      file,
      '--where',
      '{"bucket":0}',
      '--merge-payload',
      '[]'
    ).status,
    2
  );
  assert.equal(
    runJson(
      'update-where',
      file,
      '--where',
      '{"bucket":{"$bogus":1}}',
      '--payload',
      '{}'
    ).status,
    2
  );

  const human = runCli('update-where', file, '--where', '{"bucket":0}', '--payload', '{"x":1}');
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^updated \d+ records \(\d+ remain\)$/m);
});

test('init creates an empty writable snapshot', (t) => {
  const directory = scratch(t);
  const file = path.join(directory, 'new.mycs');
  const created = runJson('init', file, '--dim', '8');
  assert.equal(created.status, 0);
  assert.equal(created.body.count, 0);
  assert.equal(created.body.dim, 8);
  assert.equal(created.body.codec, 'packed-residual-e8');
  assert.equal(runJson('inspect', file).body.count, 0);

  const written = runJson(
    'put',
    file,
    '--key',
    'a',
    '--vector',
    '[1,0,0,0,0,0,0,0]',
    '--payload',
    '{"source":"init"}'
  );
  assert.equal(written.status, 0);
  assert.equal(runJson('get', file, '--key', 'a').body.payload.source, 'init');
  assert.equal(runJson('count', file).body.count, 1);
});

test('init can seed a snapshot from a batch and fits its codec', (t) => {
  const directory = scratch(t);
  const file = path.join(directory, 'seeded.mycs');
  const batch = path.join(directory, 'seed.json');
  fs.writeFileSync(
    batch,
    JSON.stringify([
      { key: 'a', vector: [1, 0, 0, 0, 0, 0, 0, 0], payload: { k: 'a' } },
      { key: 'b', vector: [0, 1, 0, 0, 0, 0, 0, 0], payload: { k: 'b' } },
      { key: 'c', vector: [0, 0, 1, 0, 0, 0, 0, 0], payload: { k: 'c' } }
    ])
  );
  const created = runJson('init', file, '--dim', '8', '--file', batch);
  assert.equal(created.status, 0);
  assert.equal(created.body.count, 3);
  assert.equal(runJson('inspect', file).body.count, 3);
  const top = runJson('search', file, '--vector', '[1,0,0,0,0,0,0,0]', '--k', '2');
  assert.equal(top.status, 0);
  assert.equal(top.body.results[0].key, 'a');
  assert.equal(top.body.results[1].key, 'b');
  assert.equal(runJson('get', file, '--key', 'c').body.payload.k, 'c');
});

test('init validates paths, dimensions, and seed vectors', (t) => {
  const directory = scratch(t);
  const file = path.join(directory, 'new.mycs');
  const batch = path.join(directory, 'bad.json');
  fs.writeFileSync(batch, JSON.stringify([{ key: 'a', vector: [1, 2] }]));

  assert.equal(runJson('init', file).status, 2);
  assert.equal(runJson('init', file, '--dim', '12').status, 2);
  assert.equal(runJson('init', file, '--dim', '8', '--file', batch).status, 2);
  assert.equal(runJson('init', file, '--dim', '8').status, 0);
  assert.equal(runJson('init', file, '--dim', '8').status, 2);

  const human = runCli('init', path.join(directory, 'human.mycs'), '--dim', '16');
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^created: /m);
  assert.match(human.stdout, /^dim: 16$/m);
  assert.match(human.stdout, /^count: 0$/m);
});

test('compact rewrites a snapshot and preserves its records', (t) => {
  const file = copySingle(t);
  const before = runJson('inspect', file).body;
  const compacted = runJson('compact', file);
  assert.equal(compacted.status, 0);
  assert.equal(compacted.body.count, before.count);
  assert.equal(compacted.body.dim, before.dim);
  assert.equal(compacted.body.mode, 'full');
  assert.ok(compacted.body.bytes > 0);
  assert.equal(runJson('inspect', file).body.count, before.count);
  assert.equal(runJson('get', file, '--key', fixture.single.keys[0]).body.found, true);

  const human = runCli('compact', file);
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^compacted: /m);
  assert.match(human.stdout, new RegExp(`^count: ${before.count}$`, 'm'));
});

test('compact rejects missing files and shard directories', (t) => {
  const directory = scratch(t);
  assert.equal(runJson('compact', path.join(directory, 'missing.mycs')).status, 3);
  assert.equal(runJson('compact', shardDir).status, 2);
});

test('scan before bounds and delete-range are half-open', (t) => {
  const directory = scratch(t);
  const file = path.join(directory, 'range.mycs');
  const batch = path.join(directory, 'range.json');
  fs.writeFileSync(
    batch,
    JSON.stringify(
      ['a', 'b', 'c', 'd', 'e'].map((key, offset) => ({
        key,
        vector: Array.from({ length: 8 }, (_, index) => (index === offset ? 1 : 0)),
        payload: { n: offset }
      }))
    )
  );
  assert.equal(runJson('init', file, '--dim', '8').status, 0);
  assert.equal(runJson('put-many', file, '--file', batch).status, 0);

  const before = runJson('scan', file, '--before', 'd');
  assert.deepEqual(before.body.results.map((item) => item.key), ['a', 'b', 'c']);
  const bounded = runJson('scan', file, '--after', 'b', '--before', 'e');
  assert.deepEqual(bounded.body.results.map((item) => item.key), ['c', 'd']);
  const reverse = runJson('scan', file, '--before', 'd', '--reverse');
  assert.deepEqual(reverse.body.results.map((item) => item.key), ['c', 'b', 'a']);

  const deleted = runJson('delete-range', file, '--start', 'b', '--end', 'd');
  assert.equal(deleted.status, 0);
  assert.equal(deleted.body.deleted, 2);
  assert.equal(deleted.body.count, 3);
  assert.deepEqual(
    runJson('scan', file).body.results.map((item) => item.key),
    ['a', 'd', 'e']
  );
  assert.equal(runJson('get', file, '--key', 'b').status, 3);

  const startOnly = runJson('delete-range', file, '--start', 'd');
  assert.equal(startOnly.body.deleted, 2);
  assert.deepEqual(runJson('scan', file).body.results.map((item) => item.key), ['a']);
  const endOnly = runJson('delete-range', file, '--end', 'a');
  assert.equal(endOnly.body.deleted, 0);
  assert.equal(endOnly.body.mode, 'unchanged');

  const human = runCli('delete-range', file, '--start', 'a');
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^deleted 1 records \(0 remain\)$/m);
});

test('delete-range needs at least one bound', (t) => {
  const file = copySingle(t);
  assert.equal(runJson('delete-range', file).status, 2);
});

test('update-range merges payloads without changing vectors', (t) => {
  const directory = scratch(t);
  const file = path.join(directory, 'update-range.mycs');
  const batch = path.join(directory, 'update-range.json');
  fs.writeFileSync(
    batch,
    JSON.stringify(
      ['a', 'b', 'c', 'd'].map((key, offset) => ({
        key,
        vector: Array.from({ length: 8 }, (_, index) => (index === offset ? 1 : 0)),
        payload: { n: offset }
      }))
    )
  );
  assert.equal(runJson('init', file, '--dim', '8').status, 0);
  assert.equal(runJson('put-many', file, '--file', batch).status, 0);
  const before = runJson('get', file, '--key', 'b').body;

  const merged = runJson(
    'update-range',
    file,
    '--start',
    'b',
    '--end',
    'd',
    '--merge-payload',
    '{"r":1}'
  );
  assert.equal(merged.status, 0);
  assert.equal(merged.body.updated, 2);
  assert.equal(merged.body.count, 4);
  const b = runJson('get', file, '--key', 'b').body;
  const c = runJson('get', file, '--key', 'c').body;
  assert.deepEqual(b.payload, { n: 1, r: 1 });
  assert.deepEqual(c.payload, { n: 2, r: 1 });
  assertVectorsClose(b.vector, before.vector);
  assert.deepEqual(runJson('get', file, '--key', 'a').body.payload, { n: 0 });
  assert.deepEqual(runJson('get', file, '--key', 'd').body.payload, { n: 3 });

  const replaced = runJson(
    'update-range',
    file,
    '--start',
    'd',
    '--payload',
    '{"r":2}'
  );
  assert.equal(replaced.body.updated, 1);
  assert.deepEqual(runJson('get', file, '--key', 'd').body.payload, { r: 2 });

  const noMatch = runJson(
    'update-range',
    file,
    '--start',
    'x',
    '--payload',
    '{"r":3}'
  );
  assert.equal(noMatch.body.updated, 0);
  assert.equal(noMatch.body.mode, 'unchanged');

  const human = runCli(
    'update-range',
    file,
    '--end',
    'b',
    '--merge-payload',
    '{"done":true}'
  );
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^updated 1 records \(4 remain\)$/m);
});

test('update-range validates bounds and payload options', (t) => {
  const file = copySingle(t);
  assert.equal(runJson('update-range', file, '--payload', '{}').status, 2);
  assert.equal(runJson('update-range', file, '--start', 'a').status, 2);
  assert.equal(
    runJson('update-range', file, '--start', 'a', '--payload', '{}', '--merge-payload', '{}')
      .status,
    2
  );
  assert.equal(
    runJson('update-range', file, '--start', 'a', '--merge-payload', '[]').status,
    2
  );
});

test('count applies key bounds and payload filters', (t) => {
  const directory = scratch(t);
  const file = path.join(directory, 'count.mycs');
  const batch = path.join(directory, 'count.json');
  fs.writeFileSync(
    batch,
    JSON.stringify(
      ['a', 'b', 'c', 'd', 'e'].map((key, offset) => ({
        key,
        vector: Array.from({ length: 8 }, (_, index) => (index === offset ? 1 : 0)),
        payload: { n: offset }
      }))
    )
  );
  assert.equal(runJson('init', file, '--dim', '8').status, 0);
  assert.equal(runJson('put-many', file, '--file', batch).status, 0);

  assert.equal(runJson('count', file).body.count, 5);
  assert.equal(runJson('count', file, '--after', 'b', '--before', 'e').body.count, 2);
  assert.equal(runJson('count', file, '--prefix', 'c').body.count, 1);
  assert.equal(runJson('count', file, '--where', '{"n":{"$gte":3}}').body.count, 2);
  const combined = runJson(
    'count',
    file,
    '--prefix',
    '',
    '--after',
    'b',
    '--before',
    'e',
    '--where',
    '{"n":{"$gte":2}}'
  );
  assert.equal(combined.status, 0);
  assert.equal(combined.body.count, 2);
  assert.equal(combined.body.after, 'b');
  assert.equal(combined.body.before, 'e');

  const human = runCli('count', file, '--before', 'c');
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^count: 2$/m);
});

test('count supports portable shard directories', (t) => {
  const directory = copyShards(t);
  const keys = fixture.sharded.keys;
  const payloads = fixture.sharded.payloads;

  const all = runJson('count', directory);
  assert.equal(all.status, 0);
  assert.equal(all.body.kind, 'sharded');
  assert.equal(all.body.count, fixture.sharded.count);
  assert.equal(all.body.shard_count, fixture.sharded.shard_count);

  const expectedRange = keys.filter(
    (key) => key > 'doc-0002' && key < 'doc-0006'
  ).length;
  assert.equal(
    runJson('count', directory, '--after', 'doc-0002', '--before', 'doc-0006').body
      .count,
    expectedRange
  );

  const expectedPrefix = keys.filter((key) => key.startsWith('doc-0000')).length;
  assert.equal(
    runJson('count', directory, '--prefix', 'doc-0000').body.count,
    expectedPrefix
  );

  const expectedBucket = payloads.filter((payload) => payload.bucket === 0).length;
  assert.equal(
    runJson('count', directory, '--where', '{"bucket":0}').body.count,
    expectedBucket
  );

  const expectedCombined = keys.filter(
    (key, index) =>
      key.startsWith('doc-01') &&
      key > 'doc-0100' &&
      key < 'doc-0110' &&
      payloads[index].bucket === 0
  ).length;
  const combined = runJson(
    'count',
    directory,
    '--prefix',
    'doc-01',
    '--after',
    'doc-0100',
    '--before',
    'doc-0110',
    '--where',
    '{"bucket":0}'
  );
  assert.equal(combined.body.count, expectedCombined);
  assert.equal(combined.body.kind, 'sharded');

  const human = runCli('count', directory);
  assert.equal(human.status, 0);
  assert.match(human.stdout, /^count: 128$/m);
});
