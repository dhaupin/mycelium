import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  buildCorpus,
  decodeD4,
  decodeE8,
  decodeE8E8,
  decodeE8HP,
  encodeD4,
  encodeE8,
  encodeE8E8,
  encodeE8HP,
  evaluateLane,
  exactTopK,
  fitD4,
  fitE8,
  fitE8HP,
  fitE8E8,
  e8HPCodecFromManifest,
  e8E8CodecFromManifest,
  highRecallLaneSpecs,
  laneId,
  laneSpecs,
  pareto,
  sweepSpecs,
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

test('high-recall lane specs are opt-in and leave the default 56 lanes unchanged', () => {
  assert.equal(laneSpecs(64).length, 56);
  const specs = highRecallLaneSpecs(64);
  assert.equal(specs.length, 6);
  const expected = {
    'e8-hp.v1.d64.b8.q6.r10': 133,
    'e8-e8.v1.d64.b8.q6.r10': 134,
    'e8-hp.v1.d64.b8.q6.r14': 165,
    'e8-e8.v1.d64.b8.q6.r14': 166,
    'e8-hp.v1.d64.b8.q6.r16': 181,
    'e8-e8.v1.d64.b8.q6.r16': 182,
  };
  assert.deepEqual(specs.map((spec) => laneId(spec)).sort(), Object.keys(expected).sort());
  for (const spec of specs) {
    assert.equal(spec.baseBits, 6);
    assert.ok([10, 14, 16].includes(spec.residualBits));
    if (spec.kernel === 'e8-hp') {
      assert.equal(fitE8HP(train, 16, 6, spec.residualBits).nbytes, 13 + Math.ceil(16 * spec.residualBits / 8) + 4);
    }
  }
  assert.equal(sweepSpecs(64).length, 56);
  assert.equal(sweepSpecs(64, 'hadamard', 123).length, 56);
  assert.equal(sweepSpecs(64, 'identity', 0, { highRecall: true }).length, 62);
  assert.equal(sweepSpecs(64, 'hadamard', 123, { highRecall: true }).length, 62);
  const transformed = highRecallLaneSpecs(64, 'hadamard', 123);
  assert.equal(laneId(transformed[0]), 'e8-hp.v1.d64.b8.q6.r10.t1-hadamard-s123');
});

test('browser lane evaluation measures both high-recall kernels', () => {
  const queries = train.slice(0, 1);
  const truth = exactTopK(train, queries, 10);
  for (const [kernel, bytes] of [['e8-hp', 37], ['e8-e8', 38]]) {
    const spec = { kernel, dim: 16, baseBits: 6, residualBits: 10 };
    const row = evaluateLane(spec, train, queries, truth);
    assert.equal(row.lane_id, `${kernel}.v1.d16.b8.q6.r10`);
    assert.equal(row.kernel, kernel);
    assert.equal(row.bytes, bytes);
    assert.ok(Number.isFinite(row.mse));
    assert.ok(row.mse < 1e-2);
    assert.ok(row.recall_at_10 >= 0 && row.recall_at_10 <= 1);
  }
});

test('high-recall fit validates dimensions and bit widths', () => {
  assert.throws(() => fitE8HP(train, 12, 6, 10), /multiple of 8/);
  assert.throws(() => fitE8HP(train, 0, 6, 10), /multiple of 8/);
  assert.throws(() => fitE8HP(train, 16, 1, 10), /baseBits/);
  assert.throws(() => fitE8HP(train, 16, 9, 10), /baseBits/);
  assert.throws(() => fitE8HP(train, 16, 6, 1), /residualBits/);
  assert.throws(() => fitE8E8(train, 16, 6, 17), /residualBits/);
});

for (const fixture of [
  {
    path: '../labs/data/codec_golden/packed_residual_e8_hp.json',
    parse: e8HPCodecFromManifest,
    encode: encodeE8HP,
    decode: decodeE8HP,
  },
  {
    path: '../labs/data/codec_golden/packed_residual_e8_e8.json',
    parse: e8E8CodecFromManifest,
    encode: encodeE8E8,
    decode: decodeE8E8,
  },
]) {
  test(`browser high-recall encode/decode matches Python golden ${fixture.path.split('/').pop()}`, () => {
    const data = JSON.parse(readFileSync(new URL(fixture.path, import.meta.url), 'utf8'));
    assert.ok(data.cases.length >= 6);
    for (const golden of data.cases) {
      const codec = fixture.parse(golden.manifest);
      assert.equal(codec.nbytes, golden.manifest.code_nbytes);
      golden.vectors.forEach((vector, index) => {
        const code = fixture.encode(codec, Float64Array.from(vector));
        assert.equal(hex(code), golden.codes_hex[index], golden.name);
        const decoded = fixture.decode(codec, code);
        assert.equal(decoded.length, golden.manifest.dim);
        assert.ok(Array.from(decoded).every(Number.isFinite));
        const raw = Buffer.from(golden.decoded_hex[index], 'hex');
        for (let coordinate = 0; coordinate < decoded.length; coordinate += 1) {
          const expected = raw.readFloatLE(coordinate * 4);
          assert.ok(
            Math.abs(decoded[coordinate] - expected) <= 1e-5 * Math.max(1, Math.abs(expected)),
            `${golden.name} coordinate ${coordinate}: ${decoded[coordinate]} != ${expected}`,
          );
        }
      });
    }
  });
}

// High-recall fits target the same E8 base bytes as Python.
test('browser high-recall fits produce the expected code width at 64D', () => {
  const corpus = buildCorpus({ dim: 64, train: 16, queries: 2, seed: 39 });
  const queries = corpus.queries;
  const truth = exactTopK(corpus.train, queries, 10);
  for (const spec of highRecallLaneSpecs(64)) {
    const row = evaluateLane(spec, corpus.train, queries, truth);
    assert.ok(row.bytes >= 133 && row.bytes <= 182);
    assert.ok(Number.isFinite(row.mse));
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
