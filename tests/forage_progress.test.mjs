import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

import {
  ForageProgressError,
  forayUnitCount,
  parseReceipt,
  poolProgress,
  progressFromEntries,
  selectReceiptPaths,
} from '../web/public/js/forage-progress.mjs';

const catalog = JSON.parse(await readFile(new URL('../web/public/data/pools.json', import.meta.url), 'utf8'));

function receipt({ shard, foray = 'mycelium-official-e8-64', signed = false, hash = null }) {
  return {
    schema: 'mycelium-forage-receipt@1',
    shard,
    foray,
    unit: { kernel: 'e8', dim: 64, base_bits: 6, residual_bits: 5, block: 0 },
    spec: {},
    corpus: { hash: 'h', profile: 'fixed-64' },
    pins: { code: 'pin', harness: 'mycelium-lane-lab@1' },
    device: 'dev-a',
    metrics: { bytes_per_code: 93, compression_ratio: 2.75, mse: 1.9e-05, recall_at_10: 0.99, query_count: 32, self_hit: 1.0 },
    receipt_hash: hash || `hash-${shard}`,
    ...(signed ? { signature: `ed25519:${'A'.repeat(43)}:${'B'.repeat(86)}` } : {}),
  };
}

test('selectReceiptPaths prefers receipts/ like the Python loader', () => {
  const picked = selectReceiptPaths([
    'haul/foray.json',
    'haul/receipts/b.json',
    'haul/receipts/a.json',
    'haul/forays/mycelium-official-e8-64/receipts/c.json',
  ]);
  assert.deepEqual(picked, ['haul/receipts/a.json', 'haul/receipts/b.json']);
});

test('selectReceiptPaths reads forays/<foray>/receipts/ when there is no receipts/', () => {
  const picked = selectReceiptPaths([
    'haul/forays/mycelium-official-e8-64/foray.json',
    'haul/forays/mycelium-official-e8-64/receipts/b.json',
    'haul/forays/mycelium-official-d4-64/receipts/a.json',
    'haul/forays/mycelium-official-d4-64/verify-report.json',
  ]);
  assert.deepEqual(picked, [
    'haul/forays/mycelium-official-d4-64/receipts/a.json',
    'haul/forays/mycelium-official-e8-64/receipts/b.json',
  ]);
});

test('selectReceiptPaths falls back to flat JSON and loose files', () => {
  assert.deepEqual(selectReceiptPaths(['haul/b.json', 'haul/a.json', 'haul/notes.txt']), ['haul/a.json', 'haul/b.json']);
  assert.deepEqual(selectReceiptPaths(['a.json', 'b.json']), ['a.json', 'b.json']);
  assert.deepEqual(selectReceiptPaths(['receipts/b.json', 'receipts/a.json']), ['receipts/a.json', 'receipts/b.json']);
  assert.deepEqual(selectReceiptPaths(['haul/foray.json']), ['haul/foray.json']);
  assert.deepEqual(selectReceiptPaths([]), []);
});

test('forayUnitCount matches the catalog grid sizes', () => {
  const counts = Object.fromEntries(catalog.pools.map((pool) => [pool.id, forayUnitCount(pool.foray)]));
  assert.deepEqual(counts, { 'e8-64': 2, 'd4-64': 2, 'e8-128': 2, 'd4-128': 2 });
});

test('poolProgress counts done units, signed, unsigned, and left per pool', () => {
  const receipts = [
    receipt({ shard: 's1', signed: true }),
    receipt({ shard: 's2', signed: false }),
    receipt({ shard: 's3', foray: 'mycelium-official-d4-64', signed: false }),
  ];
  const progress = poolProgress(receipts, catalog);
  assert.equal(progress.schema, 'mycelium-pools@1');
  assert.equal(progress.default, '*');
  assert.equal(progress.units, 8);
  assert.equal(progress.done, 3);
  assert.equal(progress.left, 5);
  assert.equal(progress.receipts, 3);
  assert.equal(progress.signed, 1);
  assert.equal(progress.unsigned, 2);
  const byId = Object.fromEntries(progress.pools.map((row) => [row.id, row]));
  assert.deepEqual(byId['e8-64'], {
    id: 'e8-64',
    title: 'E8 64D frontier',
    foray: 'mycelium-official-e8-64',
    corpus: 'fixed-64',
    units: 2,
    done: 2,
    left: 0,
    receipts: 2,
    signed: 1,
    unsigned: 1,
  });
  assert.equal(byId['d4-64'].done, 1);
  assert.equal(byId['d4-64'].left, 1);
  assert.equal(byId['e8-128'].done, 0);
  assert.equal(byId['e8-128'].left, 2);
});

test('a duplicate shard counts once as done but as two receipts', () => {
  const receipts = [receipt({ shard: 'same' }), receipt({ shard: 'same', signed: true })];
  const progress = poolProgress(receipts, catalog);
  assert.equal(progress.done, 1);
  assert.equal(progress.receipts, 2);
  assert.equal(progress.signed, 1);
  assert.equal(progress.unsigned, 1);
  assert.equal(progress.pools[0].left, 1);
});

test('poolProgress rejects a non-receipt object', () => {
  assert.throws(
    () => poolProgress([{ schema: 'mycelium-foray@1' }], catalog),
    (error) => error instanceof ForageProgressError && error.code === 'invalid_receipt',
  );
  assert.throws(
    () => parseReceipt('not json', 'receipts/a.json'),
    (error) => error instanceof ForageProgressError && error.code === 'invalid_json',
  );
  assert.throws(
    () => parseReceipt(JSON.stringify({ schema: 'mycelium-forage-receipt@1', shard: 's' }), 'receipts/a.json'),
    (error) => error instanceof ForageProgressError && /missing foray/.test(error.message),
  );
});

test('progressFromEntries selects, parses, and counts a forays/ haul', () => {
  const entries = [
    { path: 'haul/forays/mycelium-official-e8-64/foray.json', text: JSON.stringify({ schema: 'mycelium-foray@1' }) },
    {
      path: 'haul/forays/mycelium-official-e8-64/receipts/s1.json',
      text: JSON.stringify(receipt({ shard: 's1', signed: true })),
    },
    {
      path: 'haul/forays/mycelium-official-d4-64/receipts/s2.json',
      text: JSON.stringify(receipt({ shard: 's2', foray: 'mycelium-official-d4-64' })),
    },
  ];
  const progress = progressFromEntries(entries, catalog);
  assert.equal(progress.done, 2);
  assert.equal(progress.receipts, 2);
  assert.equal(progress.signed, 1);
  assert.equal(progress.unsigned, 1);
  assert.equal(progress.left, 6);
});

test('progressFromEntries fails clearly when no receipts are present', () => {
  assert.throws(
    () => progressFromEntries([{ path: 'haul/notes.txt', text: 'no json here' }], catalog),
    (error) => error instanceof ForageProgressError && error.code === 'no_receipts',
  );
  assert.throws(
    () => progressFromEntries([{ path: 'haul/foray.json', text: '{"schema":"mycelium-foray@1"}' }], catalog),
    (error) => error instanceof ForageProgressError && error.code === 'invalid_receipt' && /receipts\//.test(error.message),
  );
});
