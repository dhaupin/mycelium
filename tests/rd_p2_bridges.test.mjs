import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const {
  MyceliumSnapshot,
  validatePayload,
  validateManifest,
  compareKeys
} = require('../integrations/vant/lib/mycelium-snapshot');

test('Node snapshot search honors topK 0 and rejects non-finite queries', () => {
  const snapshot = MyceliumSnapshot.create(8, [
    { key: 'a', vector: [1, 0, 0, 0, 0, 0, 0, 0], payload: {} },
    { key: 'b', vector: [0, 1, 0, 0, 0, 0, 0, 0], payload: {} }
  ]);
  assert.deepEqual(snapshot.search([1, 0, 0, 0, 0, 0, 0, 0], 0), []);
  assert.throws(
    () => snapshot.search([NaN, 0, 0, 0, 0, 0, 0, 0], 1),
    /finite/i
  );
});

test('Node payloadAt uses the same fallback as search output', () => {
  const snapshot = MyceliumSnapshot.create(8, [
    { key: 'a', vector: [1, 0, 0, 0, 0, 0, 0, 0], payload: { text: 'hi', metadata: {} } },
    { key: 'b', vector: [0, 1, 0, 0, 0, 0, 0, 0], payload: { text: 'yo', metadata: { tag: 1 } } }
  ]);
  assert.deepEqual(snapshot.payloadAt(0), { text: 'hi', metadata: {} });
  snapshot.payloads[0] = null;
  snapshot.records[0] = { id: 'a', text: 'fallback', metadata: { tag: 2 } };
  assert.deepEqual(snapshot.payloadAt(0), {
    text: 'fallback',
    metadata: { tag: 2 }
  });
});

test('Node payload and manifest validators exist and reject bad input', () => {
  assert.equal(typeof validatePayload, 'function');
  assert.equal(typeof validateManifest, 'function');
  assert.equal(typeof compareKeys, 'function');
  assert.throws(() => validatePayload({ x: NaN }), /finite/);
  assert.throws(() => validateManifest(null), /object/);
});
