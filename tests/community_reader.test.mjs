import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

import {
  CommunitySnapshotError,
  loadCommunitySnapshot,
  parseCommunitySnapshot,
} from '../web/public/js/community-reader.mjs';

const ROOT = new URL('../web/public/data/community/', import.meta.url);
const pointer = JSON.parse(await readFile(new URL('community.manifest.json', ROOT), 'utf8'));
const snapshot = await readFile(new URL('community.mycs', ROOT));

test('community reader verifies the committed public MYCS3', async () => {
  const result = await parseCommunitySnapshot(snapshot, {
    expectedSha256: pointer.snapshot_sha256,
    expectedBytes: pointer.snapshot_bytes,
    expectedCount: pointer.record_count,
  });
  assert.equal(result.lane_visibility, 'public');
  assert.equal(result.records.length, pointer.record_count);
  assert.equal(result.manifest.count, pointer.record_count);
  assert.ok(result.records.some((record) => record.payload.type === 'proposal'));
  assert.ok(result.records.some((record) => record.payload.type === 'ballot'));
  assert.ok(result.records.some((record) => record.payload.type === 'receipt'));
  assert.ok(result.records.some((record) => record.payload.synthetic === true));
  const store = result.records.find((record) => record.payload.type === 'store').payload.data;
  assert.equal(store.roster_status, 'collecting');
  assert.equal(store.collection.roster_open, true);
  assert.equal(store.collection.ballots_open, false);
  assert.equal(store.decision.authority, 'maintainer');
  assert.ok(!result.records.some((record) => ['roster', 'vote'].includes(record.payload.type)));
});

test('community reader rejects a stale pointer hash', async () => {
  await assert.rejects(
    parseCommunitySnapshot(snapshot, { expectedSha256: '0'.repeat(64) }),
    (error) => error instanceof CommunitySnapshotError && error.code === 'stale_pointer',
  );
});

test('community reader rejects a stale pointer byte size', async () => {
  await assert.rejects(
    parseCommunitySnapshot(snapshot, {
      expectedSha256: pointer.snapshot_sha256,
      expectedBytes: pointer.snapshot_bytes + 1,
    }),
    (error) => error instanceof CommunitySnapshotError && error.code === 'stale_pointer',
  );
});

test('community loader rejects a pointer without a valid snapshot size', async () => {
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = { baseURI: 'https://example.test/community/' };
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ ...pointer, snapshot_bytes: undefined }),
  });
  try {
    await assert.rejects(
      loadCommunitySnapshot('community.manifest.json'),
      (error) => error instanceof CommunitySnapshotError && error.code === 'bad_pointer',
    );
    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ ...pointer, snapshot_bytes: pointer.snapshot_bytes + 1 }),
      arrayBuffer: async () => snapshot.buffer.slice(
        snapshot.byteOffset,
        snapshot.byteOffset + snapshot.byteLength,
      ),
    });
    await assert.rejects(
      loadCommunitySnapshot('community.manifest.json'),
      (error) => error instanceof CommunitySnapshotError && error.code === 'stale_pointer',
    );
  } finally {
    globalThis.fetch = originalFetch;
    if (originalDocument === undefined) delete globalThis.document;
    else globalThis.document = originalDocument;
  }
});

test('community reader rejects a tampered snapshot', async () => {
  const bytes = new Uint8Array(snapshot);
  bytes[Math.floor(bytes.length / 2)] ^= 0xff;
  await assert.rejects(
    parseCommunitySnapshot(bytes),
    (error) => error instanceof CommunitySnapshotError && error.code === 'checksum_mismatch',
  );
});
