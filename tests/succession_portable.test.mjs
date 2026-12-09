import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { MyceliumSnapshot } = require('../integrations/vant/lib/mycelium-snapshot');
const { ShardedSnapshot } = require('../integrations/vant/lib/sharded-snapshot');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FIXTURE_DIR = path.join(ROOT, 'labs/data/succession_node');
const fixture = JSON.parse(
  fs.readFileSync(path.join(FIXTURE_DIR, 'fixture.json'), 'utf8')
);
const singlePath = path.join(FIXTURE_DIR, fixture.single.file);
const shardDir = path.dirname(path.join(FIXTURE_DIR, fixture.sharded.manifest));

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') {
    const fields = Object.keys(value)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`);
    return `{${fields.join(',')}}`;
  }
  return JSON.stringify(value);
}

function sha256Json(value) {
  return sha256(Buffer.from(canonical(value), 'utf8'));
}

function matrixBytes(snapshot) {
  return Buffer.from(
    snapshot.matrix.buffer,
    snapshot.matrix.byteOffset,
    snapshot.matrix.byteLength
  );
}

function queryFor(name) {
  const query = fixture.queries.find((entry) => entry.name === name);
  assert.ok(query, `fixture is missing query ${name}`);
  return query.vector;
}

function assertTopK(hits, expected, label) {
  assert.deepEqual(
    hits.map((hit) => hit.id),
    expected.ids,
    `${label}: ranked ids differ from Python`
  );
  assert.equal(hits.length, expected.distances.length);
  hits.forEach((hit, index) => {
    assert.ok(
      Math.abs(hit.distance - expected.distances[index]) < 1e-4,
      `${label}: distance ${index} drifted (${hit.distance} vs ${expected.distances[index]})`
    );
  });
}

test('single Python MYCS3 reports the same lane and checksum', async () => {
  const snapshot = await MyceliumSnapshot.load(singlePath);
  assert.equal(snapshot.count, fixture.single.count);
  assert.equal(snapshot.dim, fixture.single.dim);
  assert.equal(snapshot.codec, fixture.single.codec);
  assert.equal(snapshot.manifest.base_bits, fixture.single.base_bits);
  assert.equal(snapshot.manifest.residual_bits, fixture.single.residual_bits);
  assert.equal(snapshot.codeNbytes, fixture.single.code_nbytes);
  assert.equal(snapshot.checksum, 'sha256');
  assert.equal(fs.statSync(singlePath).size, fixture.single.file_bytes);
  assert.equal(sha256(fs.readFileSync(singlePath)), fixture.single.file_sha256);
});

test('single snapshot keys and payloads match Python exactly', async () => {
  const snapshot = await MyceliumSnapshot.load(singlePath);
  assert.deepEqual(snapshot.keys, fixture.single.keys);
  assert.deepEqual(snapshot.payloads, fixture.single.payloads);
  assert.equal(sha256Json(snapshot.keys), fixture.single.keys_sha256);
  assert.equal(sha256Json(snapshot.payloads), fixture.single.payloads_sha256);
  assert.equal(sha256(Buffer.from(snapshot.codes)), fixture.single.codes_sha256);
});

test('single snapshot decoded bytes match Python exactly', async () => {
  const snapshot = await MyceliumSnapshot.load(singlePath);
  assert.equal(sha256(matrixBytes(snapshot)), fixture.single.decoded_sha256);
});

test('single snapshot top-k matches Python', async () => {
  const snapshot = await MyceliumSnapshot.load(singlePath);
  for (const expected of fixture.single.top_k) {
    const hits = snapshot.search(queryFor(expected.query), fixture.top_k);
    assertTopK(hits, expected, `single ${expected.query}`);
  }
});

test('four-shard portable set loads with the declared lane and shard checksums', async () => {
  const sharded = await ShardedSnapshot.load(shardDir);
  assert.equal(sharded.count, fixture.sharded.count);
  assert.equal(sharded.shard_count, fixture.sharded.shard_count);
  assert.equal(sharded.dim, fixture.sharded.dim);
  assert.equal(sharded.manifest.schema, fixture.sharded.schema);
  assert.equal(sharded.manifest.spec_hash, fixture.sharded.spec_hash);
  assert.deepEqual(sharded.manifest.storage, fixture.sharded.storage);

  const byId = new Map(
    sharded.manifest.shards.map((entry, index) => [entry.id, sharded.snapshots[index]])
  );
  for (const expected of fixture.sharded.shards) {
    const snapshot = byId.get(expected.id);
    assert.ok(snapshot, `missing shard ${expected.id}`);
    const file = path.join(shardDir, expected.file);
    assert.equal(snapshot.count, expected.count);
    assert.equal(snapshot.count, expected.manifest_count);
    assert.equal(snapshot.codec, expected.codec);
    assert.equal(snapshot.codeNbytes, expected.code_nbytes);
    assert.equal(snapshot.checksum, 'sha256');
    assert.equal(sha256(fs.readFileSync(file)), expected.file_sha256);
    assert.equal(sha256(fs.readFileSync(file)), expected.manifest_sha256);
    assert.equal(sha256(Buffer.from(snapshot.codes)), expected.codes_sha256);
    assert.equal(sha256(matrixBytes(snapshot)), expected.decoded_sha256);
    assert.deepEqual(snapshot.keys, expected.keys);
    assert.deepEqual(snapshot.payloads, expected.payloads);
  }
});

test('sharded keys and payloads match Python exactly', async () => {
  const sharded = await ShardedSnapshot.load(shardDir);
  const keys = sharded.snapshots.flatMap((snapshot) => snapshot.keys);
  const payloads = sharded.snapshots.flatMap((snapshot) => snapshot.payloads);
  assert.deepEqual(keys, fixture.sharded.keys);
  assert.deepEqual(payloads, fixture.sharded.payloads);
  assert.equal(sha256Json(keys), fixture.sharded.keys_sha256);
  assert.equal(sha256Json(payloads), fixture.sharded.payloads_sha256);
});

test('sharded global top-k matches Python', async () => {
  const sharded = await ShardedSnapshot.load(shardDir);
  for (const expected of fixture.sharded.top_k) {
    const hits = sharded.search(queryFor(expected.query), fixture.top_k);
    assertTopK(hits, expected, `sharded ${expected.query}`);
    assert.ok(
      hits.every(
        (hit) => Number.isInteger(hit.shard) && hit.shard >= 0 && hit.shard < fixture.sharded.shard_count
      ),
      `sharded ${expected.query}: hit shard index out of range`
    );
  }
});

function scratch(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-succession-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

test('a truncated snapshot is rejected', async (t) => {
  const directory = scratch(t);
  const raw = fs.readFileSync(singlePath);
  const truncated = path.join(directory, 'truncated.mycs');
  fs.writeFileSync(truncated, raw.subarray(0, raw.length - 8));
  await assert.rejects(() => MyceliumSnapshot.load(truncated), /truncated/i);
});

test('a tampered checksum is rejected', async (t) => {
  const directory = scratch(t);
  const raw = fs.readFileSync(singlePath);
  const corrupted = Buffer.from(raw);
  corrupted[corrupted.length - 1] ^= 0xff;
  const tampered = path.join(directory, 'tampered.mycs');
  fs.writeFileSync(tampered, corrupted);
  await assert.rejects(() => MyceliumSnapshot.load(tampered), /checksum mismatch/i);
});

test('a tampered shard is rejected before fanout', async (t) => {
  const directory = scratch(t);
  const copy = path.join(directory, 'shards');
  fs.cpSync(shardDir, copy, { recursive: true });
  const target = path.join(copy, fixture.sharded.shards[2].file);
  const raw = fs.readFileSync(target);
  raw[raw.length - 1] ^= 0xff;
  fs.writeFileSync(target, raw);
  await assert.rejects(() => ShardedSnapshot.load(copy), /checksum mismatch/i);
});
