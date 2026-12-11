import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const {
  MyceliumSnapshot,
  readDelta
} = require('../integrations/vant/lib/mycelium-snapshot');
const {
  MyceliumSnapshotConnector
} = require('../integrations/vant/lib/connectors/mycelium-snapshot');

function vectorFor(text, dim = 8) {
  return Array.from({ length: dim }, (_, index) => (text.length + index) / 10);
}

function fixture() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-vant-'));
  const file = path.join(directory, 'brain.mycs');
  const base = MyceliumSnapshot.create(8, [
    { key: 'seed', vector: vectorFor('seed'), payload: { text: 'seed' } }
  ]);
  base.save(file);
  return { directory, file };
}

test('connector writes delta records and leaves the base byte-identical', async () => {
  const { file } = fixture();
  const before = fs.readFileSync(file);
  const connector = new MyceliumSnapshotConnector({
    path: file,
    write: true,
    embed: async (text) => vectorFor(text)
  });

  const health = await connector.connect();
  assert.equal(health.connected, true);
  const first = await connector.addAsync('a', 'alpha', { tag: 'x' });
  assert.equal(first.success, true);
  assert.equal(first.mode, 'delta');
  assert.equal(first.index, 1);
  assert.deepEqual(fs.readFileSync(file), before);

  const second = await connector.addAsync('b', 'beta');
  assert.equal(second.mode, 'delta');
  assert.deepEqual(fs.readFileSync(file), before);
  assert.equal(readDelta(`${file}.delta`).length, 2);

  const reloaded = await MyceliumSnapshot.load(file);
  assert.equal(reloaded.count, 3);
  assert.deepEqual(reloaded.keys, ['seed', 'a', 'b']);
  assert.equal(reloaded.payloads[1].metadata.tag, 'x');
});

test('addBulk is one delta append and deleteBulk is one tombstone batch', async () => {
  const { file } = fixture();
  const connector = new MyceliumSnapshotConnector({
    path: file,
    write: true,
    embed: async (text) => vectorFor(text)
  });
  await connector.connect();

  const added = await connector.addBulk([
    { id: 'a', text: 'alpha' },
    { id: 'b', text: 'beta' }
  ]);
  assert.equal(added.length, 2);
  assert.deepEqual(added.map((item) => item.index), [1, 2]);
  assert.equal(readDelta(`${file}.delta`).length, 2);

  const deleted = await connector.deleteBulk(['a', 'missing']);
  assert.equal(deleted.length, 1);
  assert.equal(deleted[0].id, 'a');
  assert.equal(readDelta(`${file}.delta`).length, 3);

  const reloaded = await MyceliumSnapshot.load(file);
  assert.deepEqual(reloaded.keys, ['seed', 'b']);
});

test('repeated delta ids are last-write-wins in memory and on reload', async () => {
  const { file } = fixture();
  const snapshot = await MyceliumSnapshot.load(file);
  snapshot.append(file, [
    { id: 'seed', vector: vectorFor('first'), payload: { text: 'first' } }
  ]);
  snapshot.append(file, [
    { id: 'seed', vector: vectorFor('second'), payload: { text: 'second' } }
  ]);

  assert.equal(snapshot.count, 1);
  assert.equal(snapshot.record(0).text, 'second');
  assert.equal(snapshot.delta_duplicates, 1);
  assert.equal(snapshot.delta_duplicate_records, 1);

  const reloaded = await MyceliumSnapshot.load(file);
  assert.equal(reloaded.count, 1);
  assert.equal(reloaded.record(0).text, 'second');
  assert.equal(reloaded.delta_duplicates, 1);
});

test('compact rewrites the base and removes the delta', async () => {
  const { file } = fixture();
  const connector = new MyceliumSnapshotConnector({
    path: file,
    write: true,
    embed: async (text) => vectorFor(text)
  });
  await connector.connect();
  await connector.addAsync('a', 'alpha');
  const before = fs.readFileSync(file);

  const compacted = await connector.compact();
  assert.equal(compacted.mode, 'full');
  assert.notDeepEqual(fs.readFileSync(file), before);
  assert.equal(fs.existsSync(`${file}.delta`), false);

  const reloaded = await MyceliumSnapshot.load(file);
  assert.deepEqual(reloaded.keys, ['seed', 'a']);
});
