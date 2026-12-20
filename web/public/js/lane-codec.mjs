/* Browser/Node lane lab helpers on top of the shared codec core. */

import './codec-core.js';

const {
  fitD4,
  fitE8,
  fitE8HP,
  fitE8E8,
  encodeD4,
  decodeD4,
  encodeE8,
  decodeE8,
  decodeE8Into,
  encodeE8HP,
  decodeE8HP,
  decodeE8HPInto,
  encodeE8E8,
  decodeE8E8,
  decodeE8E8Into,
  e8HPCodecFromManifest,
  e8E8CodecFromManifest,
  hadamardForward,
  hadamardInverse,
} = globalThis.MyceliumCodec;

export {
  fitD4,
  fitE8,
  fitE8HP,
  fitE8E8,
  encodeD4,
  decodeD4,
  encodeE8,
  decodeE8,
  decodeE8Into,
  encodeE8HP,
  decodeE8HP,
  decodeE8HPInto,
  encodeE8E8,
  decodeE8E8,
  decodeE8E8Into,
  e8HPCodecFromManifest,
  e8E8CodecFromManifest,
  hadamardForward,
  hadamardInverse,
};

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

export function buildCorpus({
  dim = DIM_DEFAULT,
  train = 192,
  queries = 64,
  clusters = 6,
  seed = 39,
  outlierDims = 0,
  outlierScale = 1,
} = {}) {
  const rng = makeRng(seed);
  const centers = Array.from({ length: clusters }, () => {
    const center = new Float64Array(dim);
    for (let i = 0; i < dim; i += 1) center[i] = normal(rng);
    return center;
  });
  const outlierCount = Math.max(0, Math.min(dim, Math.floor(Number(outlierDims) || 0)));
  const sample = (label) => {
    const vector = new Float64Array(dim);
    const center = centers[label % clusters];
    for (let i = 0; i < dim; i += 1) vector[i] = center[i] + 0.35 * normal(rng);
    for (let i = 0; i < outlierCount; i += 1) vector[i] *= outlierScale;
    return vector;
  };
  const trainVectors = Array.from({ length: train }, (_, i) => sample(i));
  const queryVectors = Array.from({ length: queries }, (_, i) => sample(i + 1));
  return {
    schema: outlierCount ? 'mycelium-local-outlier-corpus@1' : 'mycelium-local-corpus@1',
    source: outlierCount
      ? `synthetic-outlier-local-seed-${seed}`
      : `synthetic-local-seed-${seed}`,
    dim,
    train: trainVectors,
    queries: queryVectors,
    clusters,
    outlier_dims: outlierCount,
    outlier_scale: outlierCount ? outlierScale : 1,
  };
}

export function laneSpecs(dim = DIM_DEFAULT, transform = 'identity', transformSeed = 0) {
  const specs = [];
  const extra = transform === 'identity'
    ? {}
    : { transform, transformSeed, transformSpec: 1 };
  for (let bits = 2; bits <= 8; bits += 1) {
    specs.push({ kernel: 'd4', dim, baseBits: bits, residualBits: 0, ...extra });
  }
  for (let base = 2; base <= 8; base += 1) {
    for (let residual = 2; residual <= 8; residual += 1) {
      specs.push({ kernel: 'e8', dim, baseBits: base, residualBits: residual, ...extra });
    }
  }
  return specs;
}

export const HIGH_RECALL_RESIDUAL_BITS = [10, 14, 16];

export function highRecallLaneSpecs(dim = DIM_DEFAULT, transform = 'identity', transformSeed = 0) {
  const specs = [];
  const extra = transform === 'identity'
    ? {}
    : { transform, transformSeed, transformSpec: 1 };
  for (const residual of HIGH_RECALL_RESIDUAL_BITS) {
    for (const kernel of ['e8-hp', 'e8-e8']) {
      specs.push({ kernel, dim, baseBits: 6, residualBits: residual, ...extra });
    }
  }
  return specs;
}

export function sweepSpecs(
  dim = DIM_DEFAULT,
  transform = 'identity',
  transformSeed = 0,
  { highRecall = false } = {},
) {
  const specs = laneSpecs(dim, transform, transformSeed);
  if (!highRecall) return specs;
  return [...specs, ...highRecallLaneSpecs(dim, transform, transformSeed)];
}

export function laneId(spec) {
  const block = spec.kernel === 'd4' ? 4 : 8;
  const suffix = spec.kernel === 'd4' ? '' : `.r${spec.residualBits}`;
  const base = `${spec.kernel}.v1.d${spec.dim}.b${block}.q${spec.baseBits}${suffix}`;
  if (!spec.transform || spec.transform === 'identity') return base;
  return `${base}.t${spec.transformSpec || 1}-${spec.transform}-s${spec.transformSeed || 0}`;
}

export function transformVectors(spec, vectors) {
  if (!spec.transform || spec.transform === 'identity') return vectors;
  if (spec.transform !== 'hadamard') throw new Error(`unsupported transform: ${spec.transform}`);
  return vectors.map((vector) => hadamardForward(vector, spec.transformSeed || 0));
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
  const fittedTrain = transformVectors(spec, train);
  const queryVectors = transformVectors(spec, queries);
  let codec;
  let codes;
  let decoded;
  if (spec.kernel === 'd4') {
    codec = fitD4(fittedTrain, spec.dim, spec.baseBits);
    codes = fittedTrain.map((vector) => encodeD4(codec, vector));
    decoded = codes.map((code) => decodeD4(codec, code));
  } else if (spec.kernel === 'e8') {
    codec = fitE8(fittedTrain, spec.dim, spec.baseBits, spec.residualBits);
    codes = fittedTrain.map((vector) => encodeE8(codec, vector));
    decoded = codes.map((code) => decodeE8(codec, code));
  } else if (spec.kernel === 'e8-hp') {
    codec = fitE8HP(fittedTrain, spec.dim, spec.baseBits, spec.residualBits);
    codes = fittedTrain.map((vector) => encodeE8HP(codec, vector));
    decoded = codes.map((code) => decodeE8HP(codec, code));
  } else if (spec.kernel === 'e8-e8') {
    codec = fitE8E8(fittedTrain, spec.dim, spec.baseBits, spec.residualBits);
    codes = fittedTrain.map((vector) => encodeE8E8(codec, vector));
    decoded = codes.map((code) => decodeE8E8(codec, code));
  } else {
    throw new Error(`browser lane evaluation does not support kernel: ${spec.kernel}`);
  }
  const fitMs = performance.now() - start;
  let mse = 0;
  for (let i = 0; i < fittedTrain.length; i += 1) {
    for (let j = 0; j < spec.dim; j += 1) {
      const delta = fittedTrain[i][j] - decoded[i][j];
      mse += delta * delta;
    }
  }
  mse /= fittedTrain.length;
  const searchStart = performance.now();
  // Query vectors stay unquantized, matching the store search path.
  const predicted = exactTopK(decoded, queryVectors, 10);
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
