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
  assert.equal(body.shards.length, fixture.sharded.shards.length);
  body.shards.forEach((shard, index) => {
    const expected = fixture.sharded.shards[index];
    assert.equal(shard.id, expected.id);
    assert.equal(shard.file, expected.file);
    assert.equal(shard.count, expected.count);
    assert.equal(shard.bytes, expected.file_bytes);
    assert.equal(shard.codec, expected.codec);
    assert.equal(shard.code_nbytes, expected.code_nbytes);
    assert.equal(shard.checksum, 'sha256');
  });
});

test('inspect-shards human output lists each shard', () => {
  const { status, stdout } = runCli('inspect-shards', shardDir);
  assert.equal(status, 0);
  assert.match(stdout, /^schema: mycelium-shard-portable@1$/m);
  assert.match(stdout, /^shards: 4$/m);
  assert.match(stdout, /^0 {2}shard-000\.mycs {2}count=45 {2}bytes=5672$/m);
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
