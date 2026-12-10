/* Browser/Node lane lab helpers on top of the shared codec core. */

import './codec-core.js';

const {
  fitD4,
  fitE8,
  encodeD4,
  decodeD4,
  encodeE8,
  decodeE8,
} = globalThis.MyceliumCodec;

export { fitD4, fitE8, encodeD4, decodeD4, encodeE8, decodeE8 };

const DIM_DEFAULT = 64;
const D4_BLOCK = 4;
const E8_BLOCK = 8;
const TWO_PI = Math.PI * 2;

export function makeRng(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

function normal(rng) {
  let u = 0;
  while (u === 0) u = rng();
  const v = rng();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(TWO_PI * v);
}

export function buildCorpus({ dim = DIM_DEFAULT, train = 192, queries = 64, clusters = 6, seed = 39 } = {}) {
  const rng = makeRng(seed);
  const centers = Array.from({ length: clusters }, () => {
    const center = new Float64Array(dim);
    for (let i = 0; i < dim; i += 1) center[i] = normal(rng);
    return center;
  });
  const sample = (label) => {
    const vector = new Float64Array(dim);
    const center = centers[label % clusters];
    for (let i = 0; i < dim; i += 1) vector[i] = center[i] + 0.35 * normal(rng);
    return vector;
  };
  const trainVectors = Array.from({ length: train }, (_, i) => sample(i));
  const queryVectors = Array.from({ length: queries }, (_, i) => sample(i + 1));
  return {
    schema: 'mycelium-local-corpus@1',
    source: `synthetic-local-seed-${seed}`,
    dim,
    train: trainVectors,
    queries: queryVectors,
    clusters,
  };
}

export function laneSpecs(dim = DIM_DEFAULT) {
  const specs = [];
  for (let bits = 2; bits <= 8; bits += 1) specs.push({ kernel: 'd4', dim, baseBits: bits, residualBits: 0 });
  for (let base = 2; base <= 8; base += 1) {
    for (let residual = 2; residual <= 8; residual += 1) {
      specs.push({ kernel: 'e8', dim, baseBits: base, residualBits: residual });
    }
  }
  return specs;
}

export function laneId(spec) {
  return spec.kernel === 'd4'
    ? `d4.v1.d${spec.dim}.b4.q${spec.baseBits}`
    : `e8.v1.d${spec.dim}.b8.q${spec.baseBits}.r${spec.residualBits}`;
}

function topK(distances, k) {
  const indices = Array.from({ length: distances.length }, (_, i) => i);
  indices.sort((a, b) => distances[a] - distances[b] || a - b);
  return indices.slice(0, k);
}

export function exactTopK(data, queries, k = 10) {
  return queries.map((query) => {
    const distances = data.map((vector) => {
      let sum = 0;
      for (let i = 0; i < query.length; i += 1) {
        const delta = vector[i] - query[i];
        sum += delta * delta;
      }
      return sum;
    });
    return topK(distances, k);
  });
}

export function evaluateLane(spec, train, queries, truth) {
  const start = performance.now();
  let codec;
  let codes;
  let decoded;
  let queryCodes;
  let decodedQueries;
  if (spec.kernel === 'd4') {
    codec = fitD4(train, spec.dim, spec.baseBits);
    codes = train.map((vector) => encodeD4(codec, vector));
    decoded = codes.map((code) => decodeD4(codec, code));
    queryCodes = queries.map((vector) => encodeD4(codec, vector));
    decodedQueries = queryCodes.map((code) => decodeD4(codec, code));
  } else {
    codec = fitE8(train, spec.dim, spec.baseBits, spec.residualBits);
    codes = train.map((vector) => encodeE8(codec, vector));
    decoded = codes.map((code) => decodeE8(codec, code));
    queryCodes = queries.map((vector) => encodeE8(codec, vector));
    decodedQueries = queryCodes.map((code) => decodeE8(codec, code));
  }
  const fitMs = performance.now() - start;
  let mse = 0;
  for (let i = 0; i < train.length; i += 1) {
    for (let j = 0; j < spec.dim; j += 1) {
      const delta = train[i][j] - decoded[i][j];
      mse += delta * delta;
    }
  }
  mse /= train.length;
  const searchStart = performance.now();
  const predicted = exactTopK(decoded, decodedQueries, 10);
  const searchMs = performance.now() - searchStart;
  let hits = 0;
  for (let i = 0; i < queries.length; i += 1) {
    const expected = new Set(truth[i]);
    for (const id of predicted[i]) if (expected.has(id)) hits += 1;
  }
  return {
    lane_id: laneId(spec),
    kernel: spec.kernel,
    bytes: codec.nbytes,
    mse,
    recall_at_10: hits / (queries.length * 10),
    fit_ms: fitMs,
    search_ms: searchMs,
    encode_ms: 0,
  };
}

export function pareto(rows) {
  return rows.filter((row) => !rows.some((other) => {
    if (other === row) return false;
    const noWorse = other.bytes <= row.bytes && other.mse <= row.mse && other.recall_at_10 >= row.recall_at_10;
    const better = other.bytes < row.bytes || other.mse < row.mse || other.recall_at_10 > row.recall_at_10;
    return noWorse && better;
  })).sort((a, b) => a.bytes - b.bytes || a.mse - b.mse);
}
