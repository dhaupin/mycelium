import test from 'node:test';
import assert from 'node:assert/strict';

import {
  buildCorpus,
  decodeD4,
  decodeE8,
  encodeD4,
  encodeE8,
  evaluateLane,
  exactTopK,
  fitD4,
  fitE8,
  laneId,
  laneSpecs,
  pareto,
} from '../web/public/js/lane-codec.mjs';

const train = Array.from({ length: 8 }, (_, i) =>
  Float64Array.from({ length: 16 }, (_, j) => Math.sin(i * 0.7 + j * 0.31) + 0.1 * j)
);

function hex(bytes) {
  return Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join('');
}

test('browser D4 bytes match the Python golden code', () => {
  const codec = fitD4(train, 16, 6);
  assert.equal(codec.nbytes, 12);
  assert.equal(hex(encodeD4(codec, train[0])), 'de19e3fdffef754b6a513204');
  const decoded = decodeD4(codec, encodeD4(codec, train[0]));
  assert.equal(decoded.length, 16);
  assert.ok(Number.isFinite(decoded[0]));
});

test('browser E8 bytes match the Python golden code', () => {
  const codec = fitE8(train, 16, 6, 5);
  assert.equal(codec.nbytes, 27);
  assert.equal(
    hex(encodeE8(codec, train[0])),
    'dd09dffcefebeb76d4a284080099215943e32bfdc632a3bff5993a'
  );
  const decoded = decodeE8(codec, encodeE8(codec, train[0]));
  assert.equal(decoded.length, 16);
  assert.ok(Number.isFinite(decoded[0]));
});

test('Hadamard lane ids and outlier recall are exposed to the worker', () => {
  const corpus = buildCorpus({
    dim: 64,
    train: 128,
    queries: 64,
    seed: 39,
    outlierDims: 8,
    outlierScale: 8,
  });
  const truth = exactTopK(corpus.train, corpus.queries, 10);
  const specs = laneSpecs(64, 'hadamard', 123);
  assert.equal(specs.length, 56);
  const spec = specs.find((row) => row.kernel === 'd4' && row.baseBits === 5);
  assert.equal(laneId(spec), 'd4.v1.d64.b4.q5.t1-hadamard-s123');
  const row = evaluateLane(spec, corpus.train, corpus.queries, truth);
  assert.equal(row.bytes, 40);
  assert.ok(row.recall_at_10 >= 0.9);
});

test('browser lane evaluation fails closed on high-recall kernels', () => {
  const queries = train.slice(0, 1);
  const truth = exactTopK(train, queries, 10);
  for (const kernel of ['e8-hp', 'e8-e8']) {
    const spec = { kernel, dim: 16, baseBits: 6, residualBits: 10 };
    assert.throws(
      () => evaluateLane(spec, train, queries, truth),
      /does not support kernel/,
    );
  }
});

test('browser worker emits a device calibration object', async () => {
  const messages = [];
  globalThis.self = { postMessage: (message) => messages.push(message) };
  try {
    await import(`../web/public/js/lane-lab-worker.mjs?calibration=${Date.now()}`);
    globalThis.self.onmessage({
      data: { type: 'run', dim: 8, train: 8, queries: 2, runs: 1, codecVersion: 'test-version' },
    });
    const done = messages.find((message) => message.type === 'done');
    assert.ok(done, 'worker posted a done message');
    assert.equal(done.calibration.kind, 'float32-dot-64x1000');
    assert.equal(done.calibration.ops, 1000);
    assert.equal(done.calibration.dim, 64);
    assert.ok(done.calibration.elapsed_ms > 0);
    assert.equal(done.codec_version, 'test-version');
  } finally {
    delete globalThis.self;
  }
});

test('local sweep covers 56 lanes and yields a Pareto frontier', () => {
  const corpus = buildCorpus({ dim: 64, train: 64, queries: 16, seed: 39 });
  const truth = exactTopK(corpus.train, corpus.queries, 10);
  const specs = laneSpecs(64);
  assert.equal(specs.length, 56);
  const rows = specs.map((spec) => evaluateLane(spec, corpus.train, corpus.queries, truth));
  assert.equal(rows.length, 56);
  assert.ok(rows.every((row) => Number.isFinite(row.mse)));
  assert.ok(rows.every((row) => row.recall_at_10 >= 0 && row.recall_at_10 <= 1));
  const frontier = pareto(rows);
  assert.ok(frontier.length > 0);
  assert.ok(frontier.length < rows.length);
});
