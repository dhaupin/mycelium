/* Fixed-corpus single-lane builder for the local browser lab.
 *
 * This module is data and local arithmetic only. It never fetches or posts.
 * The fixed profiles and generator match the Python lane bench so a browser
 * export can be checked with `mycelium lane verify`.
 */

import {
  decodeD4,
  decodeE8,
  decodeE8E8,
  decodeE8HP,
  encodeD4,
  encodeE8,
  encodeE8E8,
  encodeE8HP,
  exactTopK,
  fitD4,
  fitE8,
  fitE8E8,
  fitE8HP,
  hadamardForward,
} from './lane-codec.mjs';

const MASK = 0xffffffff;

export const FIXED_PROFILES = Object.freeze({
  'fixed-64': Object.freeze({
    name: 'fixed-64',
    dim: 64,
    train: 128,
    queries: 32,
    clusters: 8,
    seed: 3301,
    hash: 'b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1',
  }),
  'fixed-128': Object.freeze({
    name: 'fixed-128',
    dim: 128,
    train: 96,
    queries: 24,
    clusters: 8,
    seed: 3302,
    hash: 'c8b8ff35ec0178218c555d1cdac79a4fbf5b6acf589ff092a4ba1692d0595cb6',
  }),
  'fixed-128-lg': Object.freeze({
    name: 'fixed-128-lg',
    dim: 128,
    train: 512,
    queries: 128,
    clusters: 8,
    seed: 3305,
    hash: '74acfcd3d9f76f0fa9e250b99260686a2ebcec70b91777c536033ad125ffa462',
  }),
  'fixed-384': Object.freeze({
    name: 'fixed-384',
    dim: 384,
    train: 64,
    queries: 16,
    clusters: 8,
    seed: 3303,
    hash: '768ec92be6d2ed506946718e6e4a22f9bab6086cfd271c0a5532f03e77cc87d4',
  }),
  'fixed-768': Object.freeze({
    name: 'fixed-768',
    dim: 768,
    train: 48,
    queries: 12,
    clusters: 8,
    seed: 3304,
    hash: '6767a7f2cc708485b6ee02892e4568261f6658ac953d7db9ff4ca43e269df8c1',
  }),
});

export const FIXED_PROFILE_NAMES = Object.freeze(Object.keys(FIXED_PROFILES));

const D4_BLOCK = 4;
const E8_BLOCK = 8;
const FIX = 'per-block-center-scale';
const PACKING = 'little-endian-contiguous';
const KERNELS = Object.freeze({
  d4: { block: D4_BLOCK, residualMin: 0, residualMax: 0, residualDefault: 0 },
  e8: { block: E8_BLOCK, residualMin: 2, residualMax: 8, residualDefault: 5 },
  'e8-hp': { block: E8_BLOCK, residualMin: 2, residualMax: 16, residualDefault: 10 },
  'e8-e8': { block: E8_BLOCK, residualMin: 2, residualMax: 16, residualDefault: 10 },
});

function now() {
  return typeof performance !== 'undefined' && performance.now
    ? performance.now()
    : Date.now();
}

function round(value, digits) {
  return Number(Number(value).toFixed(digits));
}

function integer(value, label, minimum, maximum) {
  const number = typeof value === 'string' && value.trim() === '' ? NaN : Number(value);
  if (!Number.isInteger(number) || number < minimum || number > maximum) {
    throw new Error(`${label} must be an integer ${minimum}..${maximum}`);
  }
  return number;
}

/* Synchronous SHA-256 over bytes. Small enough for the export path and safe
 * without a secure context or WebCrypto. */
const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
  0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
  0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
  0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
  0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
  0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function rotr(value, shift) {
  return (value >>> shift) | (value << (32 - shift));
}

export function sha256Hex(bytes) {
  const input = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const length = input.length;
  const paddedLength = Math.ceil((length + 9) / 64) * 64;
  const data = new Uint8Array(paddedLength);
  data.set(input);
  data[length] = 0x80;
  const view = new DataView(data.buffer);
  const bitLength = length * 8;
  view.setUint32(paddedLength - 8, Math.floor(bitLength / 0x100000000), false);
  view.setUint32(paddedLength - 4, bitLength % 0x100000000, false);

  let h0 = 0x6a09e667;
  let h1 = 0xbb67ae85;
  let h2 = 0x3c6ef372;
  let h3 = 0xa54ff53a;
  let h4 = 0x510e527f;
  let h5 = 0x9b05688c;
  let h6 = 0x1f83d9ab;
  let h7 = 0x5be0cd19;
  const w = new Uint32Array(64);

  for (let offset = 0; offset < paddedLength; offset += 64) {
    for (let i = 0; i < 16; i += 1) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = h0;
    let b = h1;
    let c = h2;
    let d = h3;
    let e = h4;
    let f = h5;
    let g = h6;
    let h = h7;
    for (let i = 0; i < 64; i += 1) {
      const s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + s1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (s0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    h0 = (h0 + a) >>> 0;
    h1 = (h1 + b) >>> 0;
    h2 = (h2 + c) >>> 0;
    h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0;
    h5 = (h5 + f) >>> 0;
    h6 = (h6 + g) >>> 0;
    h7 = (h7 + h) >>> 0;
  }
  return [h0, h1, h2, h3, h4, h5, h6, h7]
    .map((value) => value.toString(16).padStart(8, '0'))
    .join('');
}

export function corpusHashHex(corpus) {
  const dim = corpus.dim;
  const rows = [...corpus.train, ...corpus.queries];
  const bytes = new Uint8Array(rows.length * dim * 4);
  const view = new DataView(bytes.buffer);
  let offset = 0;
  for (const vector of rows) {
    if (vector.length !== dim) throw new Error('corpus vector dimension mismatch');
    for (let index = 0; index < dim; index += 1) {
      view.setFloat32(offset, vector[index], true);
      offset += 4;
    }
  }
  return sha256Hex(bytes);
}

export function buildFixedCorpus(profileName = 'fixed-64') {
  const profile = FIXED_PROFILES[profileName];
  if (!profile) {
    throw new Error(`unknown fixed profile: ${profileName}`);
  }
  const { dim, train: trainCount, queries: queryCount, clusters, seed } = profile;
  let state = seed >>> 0;
  const next = () => {
    state = (state + 0x9e3779b9) >>> 0;
    let z = state;
    z = Math.imul(z ^ (z >>> 16), 0x85ebca6b) >>> 0;
    z = Math.imul(z ^ (z >>> 13), 0xc2b2ae35) >>> 0;
    return (z ^ (z >>> 16)) >>> 0;
  };
  const uniform = () => next() / 4294967296;
  const normalish = () => uniform() + uniform() + uniform() + uniform() - 2;

  const centers = [];
  for (let cluster = 0; cluster < clusters; cluster += 1) {
    const center = new Float64Array(dim);
    for (let index = 0; index < dim; index += 1) {
      center[index] = normalish() * 0.85;
    }
    centers.push(center);
  }
  const sample = () => {
    const label = Math.min(clusters - 1, Math.floor(uniform() * clusters));
    const center = centers[label];
    const vector = new Float64Array(dim);
    for (let index = 0; index < dim; index += 1) {
      vector[index] = Math.fround(center[index] + normalish() * 0.25);
    }
    return vector;
  };
  const train = Array.from({ length: trainCount }, () => sample());
  const queries = Array.from({ length: queryCount }, () => sample());
  const corpus = {
    schema: 'mycelium-fixed-corpus@1',
    source: `synthetic-fixed-${profileName}`,
    profile: profileName,
    dim,
    train,
    queries,
    hash: '',
  };
  corpus.hash = corpusHashHex(corpus);
  if (corpus.hash !== profile.hash) {
    throw new Error(
      `fixed corpus hash mismatch for ${profileName}: got ${corpus.hash}, expected ${profile.hash}`,
    );
  }
  return corpus;
}

function sortValue(value) {
  if (Array.isArray(value)) return value.map(sortValue);
  if (value && typeof value === 'object') {
    const sorted = {};
    for (const key of Object.keys(value).sort()) sorted[key] = sortValue(value[key]);
    return sorted;
  }
  return value;
}

export function canonicalSpecJson(spec) {
  return JSON.stringify(sortValue(spec));
}

export function utf8Bytes(text) {
  return new TextEncoder().encode(text);
}

export function laneSpecHash(spec) {
  return sha256Hex(utf8Bytes(canonicalSpecJson(spec)));
}

export function canonicalLaneId(spec) {
  const block = spec.kernel === 'd4' ? D4_BLOCK : E8_BLOCK;
  const version = Number(spec.spec ?? 1);
  let lane = `${spec.kernel}.v${version}.d${spec.dim}.b${block}.q${spec.base_bits}`;
  if (spec.kernel !== 'd4') lane += `.r${spec.residual_bits}`;
  if (spec.transform && spec.transform !== 'identity') {
    lane += `.t${spec.transform_spec ?? 1}-${spec.transform}-s${spec.transform_seed ?? 0}`;
  }
  if (spec.search) {
    const search = spec.search;
    const searchSpec = Number(search.spec ?? 1);
    const policy = String(search.policy ?? 'flat');
    const budget = Number(search.candidate_budget ?? 0);
    const nprobe = Number(search.nprobe ?? 0);
    const rerank = String(search.rerank ?? 'none');
    if (
      searchSpec !== 1 ||
      policy !== 'flat' ||
      budget !== 0 ||
      nprobe !== 0 ||
      rerank !== 'none'
    ) {
      lane += `.search-v${searchSpec}-${policy}-c${budget}-n${nprobe}-r${rerank}`;
    }
  }
  return lane;
}

function normalizeSearch(fields) {
  const raw = fields.search;
  if (raw && typeof raw === 'object') {
    if (Number(raw.spec ?? 1) !== 1) throw new Error('unsupported search spec version');
    const policy = String(raw.policy ?? 'flat').toLowerCase();
    const budget = Number(raw.candidate_budget ?? 0);
    const nprobe = Number(raw.nprobe ?? 0);
    const rerank = String(raw.rerank ?? 'none').toLowerCase();
    const canonicalExact =
      policy === 'exact' && budget === 0 && nprobe === 0 && rerank === 'exact';
    const canonicalFlat =
      policy === 'flat' && budget === 0 && nprobe === 0 && rerank === 'none';
    if (canonicalExact) {
      return {
        profile: 'exact',
        spec: { spec: 1, policy: 'exact', candidate_budget: 0, nprobe: 0, rerank: 'exact' },
      };
    }
    if (canonicalFlat) return { profile: 'flat', spec: null };
    throw new Error(
      `unsupported search profile: ${policy} c${budget} n${nprobe} r${rerank}; use flat or exact`,
    );
  }
  const policy = String(fields.searchProfile ?? fields.search_profile ?? 'flat').toLowerCase();
  if (policy === 'flat') return { profile: 'flat', spec: null };
  if (policy === 'exact') {
    return {
      profile: 'exact',
      spec: { spec: 1, policy: 'exact', candidate_budget: 0, nprobe: 0, rerank: 'exact' },
    };
  }
  throw new Error(`unsupported search profile: ${policy}; use flat or exact`);
}

export function buildLaneSpec(fields = {}) {
  const kernel = String(fields.kernel ?? 'e8').toLowerCase();
  const kernelInfo = KERNELS[kernel];
  if (!kernelInfo) throw new Error(`unsupported lane kernel: ${kernel}`);

  const profileName = fields.profile || fields.corpus_profile;
  const profile = profileName ? FIXED_PROFILES[profileName] : null;
  if (profileName && !profile) throw new Error(`unknown fixed profile: ${profileName}`);
  const dim = integer(
    fields.dim ?? profile?.dim ?? 64,
    'dim',
    kernelInfo.block,
    65536,
  );
  if (profile && dim !== profile.dim) {
    throw new Error(`lane dim ${dim} does not match profile ${profileName} dim ${profile.dim}`);
  }
  if (dim % kernelInfo.block !== 0) {
    throw new Error(`dim must be a multiple of ${kernelInfo.block} for ${kernel}`);
  }
  const baseBits = integer(
    fields.baseBits ?? fields.base_bits ?? 6,
    'base_bits',
    2,
    8,
  );
  let residualBits;
  if (kernel === 'd4') {
    const raw = fields.residualBits ?? fields.residual_bits ?? 0;
    if (Number(raw) !== 0) throw new Error('d4 lanes use residual_bits 0');
    residualBits = 0;
  } else {
    residualBits = integer(
      fields.residualBits ?? fields.residual_bits ?? kernelInfo.residualDefault,
      'residual_bits',
      kernelInfo.residualMin,
      kernelInfo.residualMax,
    );
  }
  const transform = String(fields.transform ?? 'identity').toLowerCase();
  if (!['identity', 'hadamard'].includes(transform)) {
    throw new Error(`unsupported transform: ${transform}`);
  }
  let transformSeed = 0;
  if (transform === 'hadamard') {
    if (dim % 2 !== 0) throw new Error('hadamard transform requires an even dimension');
    transformSeed = integer(
      fields.transformSeed ?? fields.transform_seed ?? 0,
      'transform_seed',
      0,
      0xffffffff,
    );
  }
  const search = normalizeSearch(fields);
  const spec = {
    spec: 1,
    kernel,
    dim,
    block: kernelInfo.block,
    base_bits: baseBits,
    residual_bits: residualBits,
    fit: FIX,
    packing: PACKING,
  };
  if (transform !== 'identity') {
    spec.transform = transform;
    spec.transform_seed = transformSeed;
    spec.transform_spec = 1;
  }
  if (search.spec) spec.search = search.spec;
  return spec;
}

function normalizeSpecInput(input, profileName) {
  if (!input || typeof input !== 'object') throw new Error('lane fields are required');
  const fields = {
    profile: profileName || input.profile || input.corpus_profile,
    kernel: input.kernel,
    dim: input.dim,
    baseBits: input.baseBits ?? input.base_bits,
    residualBits: input.residualBits ?? input.residual_bits,
    transform: input.transform,
    transformSeed: input.transformSeed ?? input.transform_seed,
    searchProfile: input.searchProfile ?? input.search_profile,
    search: input.search,
  };
  const spec = buildLaneSpec(fields);
  const searchProfile = spec.search?.policy === 'exact' ? 'exact' : 'flat';
  return { spec, searchProfile };
}

function fitAndEvaluate(spec, corpus, searchProfile) {
  const transform = spec.transform && spec.transform !== 'identity' ? spec.transform : 'identity';
  const transformSeed = spec.transform_seed ?? 0;
  const fittedTrain = transform === 'identity'
    ? corpus.train
    : corpus.train.map((vector) => hadamardForward(vector, transformSeed));
  const queryVectors = transform === 'identity'
    ? corpus.queries
    : corpus.queries.map((vector) => hadamardForward(vector, transformSeed));

  let fitMs;
  const fitStart = now();
  let codec;
  if (spec.kernel === 'd4') {
    codec = fitD4(fittedTrain, spec.dim, spec.base_bits);
  } else if (spec.kernel === 'e8') {
    codec = fitE8(fittedTrain, spec.dim, spec.base_bits, spec.residual_bits);
  } else if (spec.kernel === 'e8-hp') {
    codec = fitE8HP(fittedTrain, spec.dim, spec.base_bits, spec.residual_bits);
  } else if (spec.kernel === 'e8-e8') {
    codec = fitE8E8(fittedTrain, spec.dim, spec.base_bits, spec.residual_bits);
  } else {
    throw new Error(`unsupported lane kernel: ${spec.kernel}`);
  }
  fitMs = now() - fitStart;

  let encodeMs;
  const encodeStart = now();
  let codes;
  if (spec.kernel === 'd4') {
    codes = fittedTrain.map((vector) => encodeD4(codec, vector));
  } else if (spec.kernel === 'e8') {
    codes = fittedTrain.map((vector) => encodeE8(codec, vector));
  } else if (spec.kernel === 'e8-hp') {
    codes = fittedTrain.map((vector) => encodeE8HP(codec, vector));
  } else {
    codes = fittedTrain.map((vector) => encodeE8E8(codec, vector));
  }
  encodeMs = now() - encodeStart;

  let decodeMs;
  const decodeStart = now();
  let decoded;
  if (spec.kernel === 'd4') {
    decoded = codes.map((code) => decodeD4(codec, code));
  } else if (spec.kernel === 'e8') {
    decoded = codes.map((code) => decodeE8(codec, code));
  } else if (spec.kernel === 'e8-hp') {
    decoded = codes.map((code) => decodeE8HP(codec, code));
  } else {
    decoded = codes.map((code) => decodeE8E8(codec, code));
  }
  decodeMs = now() - decodeStart;

  const nbytes = codec.nbytes;
  let squaredError = 0;
  for (let row = 0; row < fittedTrain.length; row += 1) {
    for (let index = 0; index < spec.dim; index += 1) {
      const delta = fittedTrain[row][index] - decoded[row][index];
      squaredError += delta * delta;
    }
  }
  const mse = round(squaredError / fittedTrain.length, 8);

  const searchSource = searchProfile === 'exact' ? fittedTrain : decoded;
  const selfQueries = fittedTrain.slice(0, Math.min(32, fittedTrain.length));
  const selfPredicted = exactTopK(searchSource, selfQueries, 1);
  let selfHits = 0;
  for (let index = 0; index < selfQueries.length; index += 1) {
    if (selfPredicted[index][0] === index) selfHits += 1;
  }
  const selfHit = round(selfHits / selfQueries.length, 6);

  const truth = exactTopK(fittedTrain, queryVectors, 10);
  const searchStart = now();
  const predicted = exactTopK(searchSource, queryVectors, 10);
  const searchMs = now() - searchStart;
  let hits = 0;
  for (let row = 0; row < queryVectors.length; row += 1) {
    const expected = new Set(truth[row]);
    for (const id of predicted[row]) if (expected.has(id)) hits += 1;
  }
  const recallAt10 = round(hits / (queryVectors.length * 10), 6);

  return {
    metrics: {
      bytes_per_code: nbytes,
      compression_ratio: (spec.dim * 4) / nbytes,
      mse,
      self_hit: selfHit,
      fit_ms: round(fitMs, 2),
      encode_ms: round(encodeMs, 2),
      decode_ms: round(decodeMs, 2),
      search_ms: round(searchMs, 2),
      recall_at_10: recallAt10,
      query_count: queryVectors.length,
    },
    bytes: nbytes,
  };
}

export function evaluateFixedLane(fieldsOrSpec, profileName = null, corpusArg = null) {
  const inputProfile = fieldsOrSpec?.profile || fieldsOrSpec?.corpus_profile;
  const chosenProfile = profileName || inputProfile || 'fixed-64';
  const profile = FIXED_PROFILES[chosenProfile];
  if (!profile) throw new Error(`unknown fixed profile: ${chosenProfile}`);
  if (inputProfile && inputProfile !== chosenProfile) {
    throw new Error(
      `profile ${inputProfile} does not match the requested profile ${chosenProfile}`,
    );
  }
  const corpus = corpusArg || buildFixedCorpus(chosenProfile);
  if (corpus.profile && corpus.profile !== chosenProfile) {
    throw new Error(`corpus profile ${corpus.profile} does not match ${chosenProfile}`);
  }
  const { spec, searchProfile } = normalizeSpecInput(fieldsOrSpec, chosenProfile);
  if (spec.dim !== corpus.dim) {
    throw new Error(
      `lane dim ${spec.dim} does not match profile ${chosenProfile} dim ${corpus.dim}`,
    );
  }
  const evaluated = fitAndEvaluate(spec, corpus, searchProfile);
  return {
    profile: chosenProfile,
    corpus_hash: corpus.hash || corpusHashHex(corpus),
    lane_id: canonicalLaneId(spec),
    spec,
    spec_hash: laneSpecHash(spec),
    search_profile: searchProfile,
    ...evaluated,
  };
}

/* Evaluate one lane on a local corpus supplied by the caller.  This is the
 * same local arithmetic as evaluateFixedLane, but it never checks a fixed
 * profile and never hashes or exports corpus rows.  The returned work
 * counters cover the self-hit scan plus the held-out query scan. */
export function evaluateLocalLane(fieldsOrSpec, corpus) {
  if (!corpus || typeof corpus !== 'object') {
    throw new Error('a local corpus object is required');
  }
  const { train, queries } = corpus;
  if (!Array.isArray(train) || !Array.isArray(queries)) {
    throw new Error('local corpus needs train and queries arrays');
  }
  if (train.length === 0 || queries.length === 0) {
    throw new Error('local corpus needs at least one fit and one query vector');
  }
  const dim = Number(corpus.dim ?? train[0]?.length);
  if (!Number.isInteger(dim) || dim <= 0) {
    throw new Error('local corpus dim must be a positive integer');
  }
  for (const vector of [...train, ...queries]) {
    if (!vector || vector.length !== dim) {
      throw new Error('local corpus vector dimension mismatch');
    }
  }
  if (!fieldsOrSpec || typeof fieldsOrSpec !== 'object') {
    throw new Error('lane fields are required');
  }
  const fields = {
    ...fieldsOrSpec,
    dim: fieldsOrSpec.dim ?? dim,
  };
  const { spec, searchProfile } = normalizeSpecInput(fields, null);
  if (spec.dim !== dim) {
    throw new Error(`lane dim ${spec.dim} does not match local data dim ${dim}`);
  }
  const evaluated = fitAndEvaluate(spec, { train, queries }, searchProfile);
  const rankQueries = queries.length;
  const candidatesScanned = rankQueries * train.length;
  const bytesRead = candidatesScanned * (
    searchProfile === 'flat' ? evaluated.bytes : spec.dim * 4
  );
  return {
    lane_id: canonicalLaneId(spec),
    spec,
    spec_hash: laneSpecHash(spec),
    search_profile: searchProfile,
    dim: spec.dim,
    bytes: evaluated.bytes,
    metrics: {
      ...evaluated.metrics,
      candidates_scanned: candidatesScanned,
      bytes_read: bytesRead,
    },
  };
}

export function buildLaneSubmission(fields = {}) {
  const profile = fields.profile || fields.corpus_profile || 'fixed-64';
  if (!FIXED_PROFILES[profile]) throw new Error(`unknown fixed profile: ${profile}`);
  const evaluation = evaluateFixedLane(fields, profile, fields.corpus);
  const submitterRaw = fields.submitter == null ? 'browser-lab' : String(fields.submitter).trim();
  const submitter = submitterRaw || 'browser-lab';
  const notes = fields.notes == null ? '' : String(fields.notes).trim();
  const codeVersion =
    fields.codeVersion ?? fields.codecVersion ?? fields.code_version ?? 'unknown';
  const submission = {
    schema: 'mycelium-lane-submission@1',
    submitter: submitter.slice(0, 80),
    spec: evaluation.spec,
    spec_hash: evaluation.spec_hash,
    corpus_hash: evaluation.corpus_hash,
    corpus_profile: profile,
    code_version: String(codeVersion),
    harness_version: '1',
    metrics: evaluation.metrics,
    command: 'browser lab export (offline)',
    search_profile: evaluation.search_profile,
  };
  if (notes) submission.notes = notes.slice(0, 1000);
  return submission;
}
