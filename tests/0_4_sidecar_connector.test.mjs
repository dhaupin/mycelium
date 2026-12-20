import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { MyceliumSnapshot } = require(
  '../integrations/vant/lib/mycelium-snapshot'
);
const { MyceliumSnapshotConnector } = require(
  '../integrations/vant/lib/connectors/mycelium-snapshot'
);

function fixture() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-snapshot-connector-'));
  const file = path.join(directory, 'brain.mycs');
  const rows = [
    ['a', 'alpha', 'note', [1, 0, 0, 0, 0, 0, 0, 0]],
    ['b', 'beta', 'note', [0, 1, 0, 0, 0, 0, 0, 0]],
    ['c', 'gamma', 'other', [0, 0, 1, 0, 0, 0, 0, 0]]
  ].map(([key, text, kind, vector]) => ({
    key,
    vector,
    payload: { text, metadata: { kind } }
  }));
  MyceliumSnapshot.create(8, rows).save(file);
  return { directory, file };
}

test('snapshot connector forwards where and batches searches', async () => {
  const { directory, file } = fixture();
  try {
    const connector = new MyceliumSnapshotConnector({
      path: file,
      embed: async (text) => {
        if (text === 'alpha') return [1, 0, 0, 0, 0, 0, 0, 0];
        if (text === 'beta') return [0, 1, 0, 0, 0, 0, 0, 0];
        return [0, 0, 1, 0, 0, 0, 0, 0];
      }
    });
    const hits = await connector.searchAsync('alpha', {
      topK: 2,
      where: { metadata: { kind: 'note' } }
    });
    assert.deepEqual(
      hits.map((hit) => hit.id).sort(),
      ['a', 'b']
    );

    const batch = await connector.searchBatchAsync(
      ['alpha', [0, 1, 0, 0, 0, 0, 0, 0]],
      { topK: 2 }
    );
    assert.equal(batch.length, 2);
    assert.equal(batch[0][0].id, 'a');
    assert.equal(batch[1][0].id, 'b');

    const filteredBatch = await connector.searchBatchAsync(['gamma'], {
      topK: 2,
      where: { metadata: { kind: 'other' } }
    });
    assert.deepEqual(
      filteredBatch.map((hitsForQuery) => hitsForQuery.map((hit) => hit.id).sort()),
      [['c']]
    );
    assert.throws(
      () => connector.searchBatch(['alpha']),
      (error) => error.code === 'MYCELIUM_ASYNC_ONLY'
    );
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});
