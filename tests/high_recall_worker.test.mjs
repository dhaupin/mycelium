import test from 'node:test';
import assert from 'node:assert/strict';

const HIGH_RECALL_BYTES = new Map([
  ['e8-hp.v1.d64.b8.q6.r10', 133],
  ['e8-hp.v1.d64.b8.q6.r14', 165],
  ['e8-hp.v1.d64.b8.q6.r16', 181],
  ['e8-e8.v1.d64.b8.q6.r10', 134],
  ['e8-e8.v1.d64.b8.q6.r14', 166],
  ['e8-e8.v1.d64.b8.q6.r16', 182],
]);

let importCounter = 0;

async function runWorker(payload) {
  const messages = [];
  globalThis.self = { postMessage: (message) => messages.push(message) };
  try {
    importCounter += 1;
    await import(`../web/public/js/lane-lab-worker.mjs?high-recall=${importCounter}`);
    globalThis.self.onmessage({
      data: { type: 'run', codecVersion: 'test-version', ...payload },
    });
    return messages;
  } finally {
    delete globalThis.self;
  }
}

test('worker default sweep stays on the 56-lane task', async () => {
  const messages = await runWorker({ dim: 64, train: 24, queries: 8, seed: 39, runs: 1 });
  const done = messages.find((message) => message.type === 'done');
  assert.ok(done, 'worker posted a done message');
  assert.equal(done.schema, 'mycelium-browser-job@1');
  assert.equal(done.task_id, 'local-synthetic-56');
  assert.equal(done.network, false);
  assert.equal(done.verification, false);
  assert.equal(done.rows.length, 56);
  assert.equal(done.corpus.lanes, 56);
  assert.equal(done.corpus.high_recall, undefined);
  assert.ok(!done.rows.some((row) => row.kernel === 'e8-hp' || row.kernel === 'e8-e8'));
  const byId = new Map(done.rows.map((row) => [row.lane_id, row]));
  assert.ok(done.pareto_ids.length > 0);
  for (const id of done.pareto_ids) assert.ok(byId.has(id));
  assert.ok(done.rows.every((row) => row.runs === 1 && (row.pareto_runs === 0 || row.pareto_runs === 1)));
  const cheapest = done.rows.reduce((best, row) => (row.bytes < best.bytes ? row : best), done.rows[0]);
  assert.equal(done.best_bytes.lane_id, cheapest.lane_id);
  assert.equal(done.best_bytes.bytes, cheapest.bytes);
});

test('worker opt-in high-recall sweep adds the six reviewed lanes', async () => {
  const messages = await runWorker({
    dim: 64,
    train: 24,
    queries: 8,
    seed: 39,
    runs: 1,
    highRecall: true,
  });
  const done = messages.find((message) => message.type === 'done');
  assert.ok(done, 'worker posted a done message');
  assert.equal(done.task_id, 'local-synthetic-62');
  assert.equal(done.corpus.lanes, 62);
  assert.equal(done.corpus.high_recall, true);
  assert.equal(done.rows.length, 62);
  const byId = new Map(done.rows.map((row) => [row.lane_id, row]));
  for (const [id, bytes] of HIGH_RECALL_BYTES) {
    const row = byId.get(id);
    assert.ok(row, `${id} is present`);
    assert.equal(row.bytes, bytes);
    assert.equal(row.kernel, id.slice(0, id.indexOf('.v1')));
    assert.ok(Number.isFinite(row.mse) && row.mse >= 0);
    assert.ok(row.recall_at_10 >= 0 && row.recall_at_10 <= 1);
    assert.equal(row.runs, 1);
    assert.ok(row.pareto_runs === 0 || row.pareto_runs === 1);
  }
  assert.ok(done.pareto_ids.length > 0);
  for (const id of done.pareto_ids) assert.ok(byId.has(id));
  assert.ok(done.rows.every((row) => row.runs === 1));
  const cheapest = done.rows.reduce((best, row) => (row.bytes < best.bytes ? row : best), done.rows[0]);
  assert.equal(done.best_bytes.bytes, cheapest.bytes);
});

test('worker opt-in high-recall sweep applies the Hadamard suffix', async () => {
  const messages = await runWorker({
    dim: 64,
    train: 24,
    queries: 8,
    seed: 39,
    runs: 1,
    transform: 'hadamard',
    transformSeed: 123,
    highRecall: true,
  });
  const done = messages.find((message) => message.type === 'done');
  assert.ok(done, 'worker posted a done message');
  assert.equal(done.rows.length, 62);
  assert.equal(done.corpus.lanes, 62);
  assert.equal(done.corpus.transform, 'hadamard');
  assert.equal(done.corpus.transform_seed, 123);
  const ids = new Set(done.rows.map((row) => row.lane_id));
  for (const base of HIGH_RECALL_BYTES.keys()) {
    assert.ok(ids.has(`${base}.t1-hadamard-s123`), `${base} has the Hadamard suffix`);
  }
});
