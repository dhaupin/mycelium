import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

import {
  CommunitySnapshotError,
  parseCommunitySnapshot,
} from '../web/public/js/community-reader.mjs';

const ROOT = new URL('../web/public/data/community/', import.meta.url);
const pointer = JSON.parse(await readFile(new URL('community.manifest.json', ROOT), 'utf8'));
const snapshot = await readFile(new URL('community.mycs', ROOT));

test('community reader verifies the committed public MYCS3', async () => {
  const result = await parseCommunitySnapshot(snapshot, {
    expectedSha256: pointer.snapshot_sha256,
    expectedCount: pointer.record_count,
  });
  assert.equal(result.lane_visibility, 'public');
  assert.equal(result.records.length, pointer.record_count);
  assert.equal(result.manifest.count, pointer.record_count);
  assert.ok(result.records.some((record) => record.payload.type === 'proposal'));
  assert.ok(result.records.some((record) => record.payload.type === 'receipt'));
  assert.ok(result.records.some((record) => record.payload.synthetic === true));
});

test('community reader rejects a stale pointer hash', async () => {
  await assert.rejects(
    parseCommunitySnapshot(snapshot, { expectedSha256: '0'.repeat(64) }),
    (error) => error instanceof CommunitySnapshotError && error.code === 'stale_pointer',
  );
});

test('community reader rejects a tampered snapshot', async () => {
  const bytes = new Uint8Array(snapshot);
  bytes[Math.floor(bytes.length / 2)] ^= 0xff;
  await assert.rejects(
    parseCommunitySnapshot(bytes),
    (error) => error instanceof CommunitySnapshotError && error.code === 'checksum_mismatch',
  );
});
